"""Per-press state and capture loop shared by batch and streaming recognizers."""
import math
import queue
import time
from dataclasses import dataclass, field

import numpy as np

from .audio import SR, db
from .groq_client import CancelHandle


@dataclass
class Recording:
    hands_free: bool = False
    cancel: CancelHandle = field(default_factory=CancelHandle)
    released: float = 0.0
    samples: int = 0
    quiet: int = 0
    peak: float = -math.inf
    stalled: bool = False

    def finish(self):
        if not self.released:
            self.released = time.perf_counter()

    def capture(self, mic, sink, *, tail, stall, idle, maximum):
        chunks = mic._open_mic()
        heard = time.monotonic()
        reopened = stopping = False

        def feed(block):
            if not len(block):
                return
            volume = db(block)
            self.samples += len(block)
            self.peak = max(volume, self.peak)
            self.quiet = self.quiet + len(block) if volume < -45 else 0
            sink.add(block)

        try:
            while not self.cancel.cancelled:
                try:
                    frame = chunks.get(timeout=0.05)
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
                    heard = time.monotonic()
                    feed(frame)
                quiet = getattr(sink, "quiet", self.quiet)
                if not self.released and (self.samples >= maximum * SR or
                                          (self.hands_free and quiet >= idle * SR)):
                    self.finish()
                    mic.on_auto_stop()
                if self.released:
                    if not stopping:
                        stopping = True
                        if hasattr(sink, "stopping"):
                            sink.stopping()
                    if time.perf_counter() >= self.released + tail:
                        break
        finally:
            mic._release_mic()
            if self.stalled:
                mic.close()
        while not self.cancel.cancelled and not chunks.empty():
            feed(chunks.get_nowait())


class OnlineSession:
    """All Nemotron stream operations run on the single local inference thread."""
    def __init__(self, executor, factory):
        self.executor = executor
        self.factory = factory
        self.stream = None
        self.jobs = []
        self.frames = []

    def _feed(self, frame):
        if self.stream is None:
            self.stream = self.factory()
        self.stream.accept(frame)

    def add(self, frame):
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
        return self.executor.submit(self.stream.finish).result() if self.stream else ""
