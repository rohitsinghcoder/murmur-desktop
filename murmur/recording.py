"""Per-press state and capture loop shared by batch and streaming recognizers."""
import math
import queue
import time
from collections import deque
from dataclasses import dataclass, field

import numpy as np

from .audio import BLOCK, SR, db, meter_level
from .groq_client import CancelHandle

# Muted or blocked microphones can deliver exact zeros or a little dither.
SILENT_DB = -80.0
_WAKE = object()


def stop_tail(quiet_samples, full):
    """Like Android's quick stop, count a clear pause toward the final syllable's padding."""
    if quiet_samples >= 0.35 * SR:
        return 0.0
    if quiet_samples >= 0.15 * SR:
        return min(full, 0.05)
    return full


@dataclass
class Recording:
    hands_free: bool = False
    provider: str = "offline"
    cancel: CancelHandle = field(default_factory=CancelHandle)
    released: float = 0.0
    samples: int = 0
    quiet: int = 0
    peak: float = -math.inf
    stalled: bool = False
    _chunks: queue.Queue | None = field(default=None, init=False, repr=False)

    def wake(self):
        chunks = self._chunks
        if chunks is not None:
            chunks.put(_WAKE)

    def finish(self):
        if not self.released:
            self.released = time.perf_counter()
        self.wake()

    def capture(self, mic, start_sink, *, tail, stall, idle, maximum):
        chunks = mic._open_mic()
        self._chunks = chunks
        if self.released or self.cancel.cancelled:
            chunks.put(_WAKE)
        heard = time.monotonic()
        reopened = False
        remaining_tail = None
        sink = None
        # Keep the onset, but don't load a model or start streaming a muted mic.
        lead = deque(maxlen=round(0.2 * SR / BLOCK))
        pause = 0

        def feed(block):
            nonlocal sink, pause
            if not len(block):
                return
            volume = db(block)
            mic.on_level(meter_level(volume))
            self.samples += len(block)
            self.peak = max(volume, self.peak)
            self.quiet = self.quiet + len(block) if volume < -45 else 0
            # More conservative than the hands-free threshold: a soft last word
            # or an uncertain start still gets the full tail.
            pause = pause + len(block) if volume < -51 and self.peak >= -45 else 0
            if sink is None:
                if volume < SILENT_DB:
                    lead.append((block, volume))
                    return
                sink = start_sink()
                for frame, loudness in lead:
                    sink.add(frame, loudness)
                lead.clear()
            sink.add(block, volume)

        try:
            while not self.cancel.cancelled:
                timeout = 0.05
                if self.released and remaining_tail is not None:
                    timeout = max(0.005, min(0.05, self.released + remaining_tail - time.perf_counter()))
                try:
                    frame = chunks.get(timeout=timeout)
                except queue.Empty:
                    if not self.released and time.monotonic() - heard >= stall:
                        if reopened:
                            self.stalled = True
                            self.finish()
                        else:
                            reopened = True
                            heard = time.monotonic()
                            try:
                                mic._reopen_mic()
                            except Exception:
                                self.stalled = True
                                self.finish()
                else:
                    if frame is not _WAKE:
                        heard = time.monotonic()
                        feed(frame)
                if self.cancel.cancelled:
                    break
                quiet = getattr(sink, "quiet", self.quiet)
                if not self.released and (self.samples >= maximum * SR or
                                          (self.hands_free and quiet >= idle * SR)):
                    self.finish()
                    mic.on_auto_stop()
                if self.released:
                    if remaining_tail is None:
                        remaining_tail = stop_tail(pause, tail)
                        if hasattr(sink, "stopping"):
                            sink.stopping()
                    elif not pause:
                        remaining_tail = tail  # speech resumed in the tail
                    if time.perf_counter() >= self.released + remaining_tail:
                        break
        finally:
            self._chunks = None
            mic._release_mic()
            if self.stalled:
                mic.close()
        while not self.cancel.cancelled and not chunks.empty():
            frame = chunks.get_nowait()
            if frame is not _WAKE:
                feed(frame)


class OnlineSession:
    """All Nemotron stream operations run on the single local inference thread."""
    def __init__(self, executor, factory):
        self.executor = executor
        self.factory = factory
        self.stream = None
        self.jobs = []
        self.frames = []
        self.quiet = 0  # trailing quiet samples (below -45 dB), subtracted from flush padding

    def _feed(self, frame):
        if self.stream is None:
            self.stream = self.factory()
        self.stream.accept(frame)

    def add(self, frame, volume=None):
        if volume is None:
            volume = db(frame)
        self.quiet = self.quiet + len(frame) if volume < -45 else 0
        self.frames.append(frame)
        if len(self.frames) >= 4:
            self._flush()

    def _flush(self):
        if self.frames:
            self.jobs.append(self.executor.submit(self._feed, np.concatenate(self.frames)))
            self.frames.clear()

    def abort(self):
        for job in self.jobs:
            job.cancel()

    def text(self):
        self._flush()
        for job in self.jobs:
            job.result()
        if not self.stream:
            return ""
        # Real trailing silence already flushed part of Nemotron's 1120 ms lookahead window.
        tail_s = max(0.15, 1.2 - self.quiet / SR)
        return self.executor.submit(self.stream.finish, tail_s).result()
