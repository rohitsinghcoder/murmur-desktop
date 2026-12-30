"""Records from the microphone and turns it into text.

The model transcribes whole stretches of audio, so to keep the wait after you stop short:
- at every short pause, what you've said so far is transcribed in the background. If you stop
  after such a pause (the usual case), that result is used and the text appears right away;
- long dictations are finished piece by piece while you keep talking, cut at natural pauses.
  Each piece is transcribed with a couple of seconds of audio either side of it, and only the
  words heard inside the piece are kept (the model reports when it heard each word). The model
  so always hears a sentence around the cut, and a pause mid-sentence doesn't turn into a full
  stop and a capital letter.

The mic is read on its own (audio callback) thread and queued, so a slow step never makes the
recorder drop audio.
"""
import gc
import logging
import math
import queue
import threading
import time
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
from typing import Callable

import numpy as np
import sounddevice as sd

from . import casing, cleanup, engine, gemini, groq_client, mics, pipeline, providers, retry_cache, vocabulary
from .recording import Recording, OnlineSession, SILENT_DB
from .audio import BLOCK, SR, db, level  # noqa: F401 (also used as dictation.SR etc.)

log = logging.getLogger(__name__)
# Audio kept after the stop, for a word still being finished.
TAIL_S = 0.2
# Frames louder than this count as speech. Room noise on a laptop mic is around -52 dB.
VOICE_DB = -45.0
# In a noisier room (a fan, air conditioning, the laptop's own fan under load) the room itself
# passes VOICE_DB, and with no pauses heard nothing is transcribed until the stop: 26 s of
# speech with noise at -43 dB took 2.5 s after it, against nothing with -47 dB. So speech must
# also be this much louder than the room, which is the quietest frame of the last NOISE_WINDOW_S
# (the gaps between words). A headset that gates its noise sends digital silence there, which
# leaves VOICE_DB in charge.
NOISE_MARGIN_DB = 10.0
NOISE_WINDOW_S = 3.0
# While speech goes on, frames down to this much quieter still count as speech (but always this
# much above the room). Without it, "Let me know what you think" lost a softer "think".
HOLD_DB = 6.0
HOLD_ABOVE_NOISE_DB = 4.0
# Transcribe in the background after this much quiet following speech...
SPECULATE_AFTER_S = 0.3
# ...or at the release, after this much: then that's ready by the end of the tail (TAIL_S),
# rather than starting after it (100-220 ms sooner).
RELEASE_QUIET_S = 0.1
# Once this much speech is unfinished, finish it at the next pause of CUT_PAUSE_S...
CUT_AFTER_S = 5.0
CUT_PAUSE_S = 0.35
# ...and as it grows, at ever shorter ones: CUT_PAUSE_MIN_S once it's CUT_SHORTEN_S longer. A
# fluent talker rarely pauses long, and whatever is unfinished at the stop is what you wait for.
# Short pauses are safe cuts: each piece still hears the audio around it.
CUT_PAUSE_MIN_S = 0.15
CUT_SHORTEN_S = 4.0
# ...or anyway at this length. (Each decode's memory stays reserved by onnxruntime until the
# model is unloaded: a 20 s piece needs about 265 MB less than a 30 s one.)
MAX_OPEN_S = 20.0
# Audio either side of a piece that the model hears for context, without keeping its words.
CONTEXT_S = 2.0
LOOKAHEAD_S = 1.5
# Judged only on dictations at least this long; a stream can start with a few empty blocks.
SILENT_MIN_S = 1.0
# Opening the mic takes 40-75 ms, and this laptop's mic then fades in over about 300 ms, which
# clips a first word said right away. So the stream stays open this long after a dictation and
# the next one starts at full level (and the stop no longer waits ~65 ms for it to close). Not
# for ever: Windows shows the mic as in use while it's open. Audio between dictations is dropped.
MIC_KEEP_OPEN_S = 10.0
# Hands-free dictation finishes by itself (delivering the text) after this long without speech,
# so a forgotten one doesn't keep the mic open for ever. Long enough to stop and think.
HANDS_FREE_IDLE_S = 60.0
# A dictation finishes by itself at this length: a hotkey stuck down, or hands-free left on by a
# television, mustn't record for ever.
MAX_DICTATION_S = 30 * 60.0
# A mic that sends no audio for this long while recording (a stream stalled by sleep, a driver
# reset) is opened again, once; then the dictation stops with a message.
MIC_STALL_S = 1.0


PUNCTUATION = ",.;:!?"


Tokens = list[tuple[str, float]]


@dataclass
class DictationTag:
    """Metadata attached to one dictation by App; updated with source and Voice-Edit flags."""
    app: str | None = None
    context_future: Future | None = None
    before_cursor: str | None = None
    selected_text: str | None = None
    source_label: str = ""
    short_source: str = ""
    replace_selection: bool = False
    target: tuple | None = None
    private: bool = False
    exact: bool = False
    released: float = 0.0
    caret: tuple = (None, 0.0)
    learn: bool = True
    save_history: bool = True


class Session:
    """The audio of one dictation, and the background transcription of it.

    `decode` turns audio into text pieces with the time each was heard (engine.tokens).
    """

    def __init__(self, decode: Callable[[np.ndarray], Tokens], executor: ThreadPoolExecutor):
        self.decode = decode
        self.executor = executor
        self.frames: list[np.ndarray] = []
        self.base = 0  # the sample frames[0] starts at: audio before it is no longer needed
        self.samples = 0
        self.done_until = 0  # samples before this are in `pieces`
        self.first_voice = -1  # start of the first loud frame, in samples
        self.last_voice = -1  # end of the last loud frame, in samples
        self.quiet = 0  # samples of quiet at the end
        self.cut_at: int | None = None  # a pause where the next piece will end
        self.pieces: list[Future] = []  # finished pieces' text, in order
        self.guess: tuple[int, Future] | None = None  # (samples covered, text of the rest)
        self.loudest = -math.inf  # dB of the loudest frame
        self.recent: deque[float] = deque(maxlen=round(NOISE_WINDOW_S * SR / BLOCK))  # frames' dB

    @property
    def noise_db(self) -> float:
        """The room's loudness: the quietest recent frame."""
        return min(self.recent, default=-math.inf)

    @property
    def voice_db(self) -> float:
        """Frames louder than this are speech."""
        return max(VOICE_DB, self.noise_db + NOISE_MARGIN_DB)

    @property
    def silent(self) -> bool:
        """The mic gave nothing but digital silence (muted or blocked), not just a quiet room."""
        return self.samples >= SILENT_MIN_S * SR and self.loudest < SILENT_DB

    def _audio(self) -> np.ndarray:
        """The audio from `base` on."""
        if len(self.frames) > 1:
            self.frames = [np.concatenate(self.frames)]
        return self.frames[0] if self.frames else np.zeros(0, np.float32)

    def _forget(self):
        """Lets go of the audio before the context the next piece hears: a long dictation would
        otherwise keep all of it (about 230 MB an hour) and copy it all for every piece."""
        keep = self.done_until - int(CONTEXT_S * SR)
        if keep > self.base:
            self.frames = [self._audio()[keep - self.base:].copy()]
            self.base = keep

    def _transcribe(self, keep_to: float) -> Future:
        """Text heard between `done_until` and `keep_to` (samples), transcribed with context.
        Whole words, by when each began: a word's pieces and the punctuation after it can be
        heard either side of the cut ("spr|int", "memory|?"), and each piece's decode would
        then add its own (a doubled "sprintint", a "?" turned into a ".")."""
        start = max(0, self.done_until - int(CONTEXT_S * SR))
        # On piece 0, skip long leading dead silence (> 0.3 s) while keeping 0.2 s lead-in;
        # `start` shifts word timestamps identically so piece boundaries stay exact.
        if (self.done_until == 0 and self.first_voice > int(0.3 * SR)
                and (keep_to == float("inf") or self.first_voice < keep_to)):
            start = max(0, self.first_voice - int(0.2 * SR))
        # A piece hears LOOKAHEAD_S past its end, no more (its cut may have waited, see add).
        end = None if keep_to == float("inf") else int(keep_to + LOOKAHEAD_S * SR) - self.base
        audio = self._audio()[start - self.base:end]
        keep_from = self.done_until

        def run() -> str:
            heard = vocabulary.words(self.decode(audio))
            return "".join(tok for word in heard if keep_from <= start + word[0][1] * SR < keep_to
                           for tok, _ in word)

        return self.executor.submit(run)

    def add(self, frame: np.ndarray, volume: float | None = None):
        self.frames.append(frame)
        self.samples += len(frame)
        loudness = db(frame) if volume is None else volume
        self.loudest = max(self.loudest, loudness)
        self.recent.append(loudness)
        # Speech trails off: once going, it counts down to HOLD_DB quieter, so a softly spoken
        # last word isn't taken for the pause after it (and left out of the background result).
        speech = self.voice_db if self.quiet else max(self.voice_db - HOLD_DB, self.noise_db + HOLD_ABOVE_NOISE_DB)
        if loudness > speech:
            if self.first_voice < 0:
                self.first_voice = self.samples - len(frame)
            self.last_voice = self.samples
            self.quiet = 0
        else:
            self.quiet += len(frame)

        spoke = self.last_voice > self.done_until
        if self.cut_at is None:
            open_samples = self.samples - self.done_until
            if spoke and open_samples >= CUT_AFTER_S * SR and self.quiet >= cut_pause(open_samples / SR) * SR:
                self.cut_at = self.samples - self.quiet // 2
            elif open_samples >= MAX_OPEN_S * SR:
                self.cut_at = self.samples  # no pause for a long time: cut anyway
        # A background guess with nothing said since covers it all: the cut waits until speech
        # comes again. (Cutting during a pause before the release made the text wait for a new
        # piece and decode, ~1 s, and doubled the end of a word at the needless cut.)
        current = self.guess is not None and self.last_voice <= self.guess[0]
        if self.cut_at is not None and self.samples >= self.cut_at + LOOKAHEAD_S * SR and not current:
            if self.guess:
                self.guess[1].cancel()  # outdated by the piece; skipped if it hasn't started
            self.pieces.append(self._transcribe(self.cut_at))
            self.done_until, self.cut_at, self.guess = self.cut_at, None, None
            self._forget()
        elif (spoke and self.quiet >= SPECULATE_AFTER_S * SR
              # One background guess at a time; a newer one follows when it's done.
              and (self.guess is None or (self.guess[1].done() and self.guess[0] < self.last_voice))):
            self.guess = (self.samples, self._transcribe(float("inf")))

    def abort(self):
        for job in self.pieces:
            job.cancel()
        if self.guess:
            self.guess[1].cancel()

    def stopping(self):
        """The hotkey was let go: if speech already ended RELEASE_QUIET_S ago, transcribe it now
        rather than after the tail. text() uses it only if nothing was said in the tail."""
        spoke = self.last_voice > self.done_until
        if (spoke and self.quiet >= RELEASE_QUIET_S * SR
                and (self.guess is None or self.guess[0] < self.last_voice)):
            if self.guess is not None:
                self.guess[1].cancel()  # outdated; skipped if not started, else fresh decode queues right behind it
            self.guess = (self.samples, self._transcribe(float("inf")))

    def text(self) -> str:
        """The whole transcript. Blocks until the transcription is done."""
        if self.guess and self.last_voice <= self.guess[0]:
            # Nothing was said after the last background transcription: use it.
            last = self.guess[1]
        else:
            if self.guess:
                self.guess[1].cancel()  # outdated; skipped if it hasn't started yet
            last = self._transcribe(float("inf"))
        return join([f.result() for f in self.pieces] + [last.result()]).strip()


def cut_pause(open_s: float) -> float:
    """The pause that finishes a piece, once `open_s` seconds are unfinished (CUT_AFTER_S or more)."""
    t = min(1.0, max(0.0, (open_s - CUT_AFTER_S) / CUT_SHORTEN_S))
    return CUT_PAUSE_S - (CUT_PAUSE_S - CUT_PAUSE_MIN_S) * t


def join(pieces: list[str]) -> str:
    """Pieces' text in order. A comma or full stop right at a cut can be heard on both sides of
    it ("observed Phebe,, turning"), so one mark is kept there. When the two sides heard different
    marks (",." or ".,"), the later piece's: it agrees with the capital (or not) after it. Except
    that a question or exclamation mark outranks a full stop: both end the sentence."""
    out = ""
    for piece in pieces:
        head, tail = piece.lstrip(), out.rstrip()
        if tail and head and head[0] in PUNCTUATION and tail[-1] in PUNCTUATION:
            if tail[-1] == head[0] or (tail[-1] in "?!" and head[0] == "."):
                piece = head[1:]
            else:
                out, piece = tail[:-1], head
        if tail and piece.lstrip()[:1] not in PUNCTUATION:
            piece = _agree(out, piece)
        out += piece
    return out


def _agree(before: str, piece: str) -> str:
    """The first word after a cut, capitalised as the punctuation before it says: each piece was
    decoded on its own, and may have started a sentence where the other didn't ("file. every",
    "said, That"). Only common words lose a capital, as with casing.continue_sentence."""
    head = piece.lstrip()
    lead, word = piece[:len(piece) - len(head)], head.split()[0].rstrip(PUNCTUATION) if head else ""
    if not word:
        return piece
    if before.rstrip()[-1:] in ".?!":
        if word[0].islower():
            return lead + head[0].upper() + head[1:]
    elif word[0].isupper() and word != "I" and not word.isupper() and word.lower() in casing.COMMON:
        return lead + head[0].lower() + head[1:]
    return piece


def _snapshot_cfg(cfg: dict | None) -> dict | None:
    """Fast shallow snapshot of a settings dict: copies mutable list/dict containers once without
    copy.deepcopy's per-string traversal over vocabulary/dictionary/snippets."""
    if cfg is None:
        return None
    out = dict(cfg)
    for k, v in cfg.items():
        if isinstance(v, list):
            out[k] = [list(x) if isinstance(x, list) else x for x in v]
        elif isinstance(v, dict):
            out[k] = {
                dk: (list(dv) if isinstance(dv, list) else dict(dv) if isinstance(dv, dict) else dv)
                for dk, dv in v.items()
            }
    return out


class Dictation:
    """One reusable dictation runner. Callbacks run on a background thread.

    Supports:
    - Hybrid Cloud (Groq Whisper v3/Turbo + Smart AI cleanup + Voice-Edit) with progressive
      chunking, automatic offline fallback, and failed-clip retry preservation.
    - Local offline mode via NVIDIA Parakeet TDT 0.6B v2 (piece-by-piece with pause speculation)
      or NVIDIA Nemotron 3.5 ASR Streaming 0.6B (40 languages, streamed live while talking).

    A new dictation can start while the last one is still being transcribed (a press right after
    a release used to go unheard): only the recording is one at a time. Each dictation then ends
    with exactly one callback (on_done, on_silent, on_error or on_dropped), in the order they were
    started. `tag`, given to listen(), comes back with on_done.
    """

    def __init__(
        self,
        rec,
        on_level: Callable[[float], None] = lambda value: None,
        on_done: Callable[[str, int, int, object], None] = lambda text, audio_ms, latency_ms, tag: None,
        on_error: Callable[[str], None] = lambda message: None,
        on_silent: Callable[[], None] = lambda: None,
        on_auto_stop: Callable[[], None] = lambda: None,
        on_dropped: Callable[[], None] = lambda: None,
        mic: str = "",
        tidy: Callable[[str], str] = cleanup.tidy,
        vocab: vocabulary.Vocabulary | None = None,
        get_config: Callable[[], dict] | None = None,
        client: groq_client.GroqClient | None = None,
        on_voice_edit: Callable[[bool], None] = lambda active: None,
        on_retry_changed: Callable[[], None] = lambda: None,
        reduce_cpu: bool = False,
    ):
        self.rec = rec
        self.reduce_cpu = reduce_cpu
        self._rec_kind: str | None = "parakeet" if rec is not None else None
        self._rec_hotwords: bool = rec is not None
        self.tidy = tidy
        self.vocab = vocab  # terms to listen for (vocabulary.py); replaced when settings change
        self.get_config = get_config
        self.client = client or groq_client.default_client
        self.on_level = on_level
        self.on_done = on_done
        self.on_error = on_error
        self.on_silent = on_silent  # instead of on_done, when the mic recorded only silence
        self.on_auto_stop = on_auto_stop  # finished by itself (hands-free, or too long); on_done follows
        self.on_dropped = on_dropped  # instead of on_done, when it was cancelled
        self.on_voice_edit = on_voice_edit
        self.on_retry_changed = on_retry_changed
        self.mic = mic  # the microphone's name, "" for Windows' default (mics.find)
        self._active = Recording()
        # One local transcription at a time: they share the model and the CPU.
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="murmur-decode")
        # Network pool for progressive Groq STT chunks, speculative LLM cleanup, and TLS warm-up.
        self._net_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="murmur-net")
        self._live = threading.Lock()  # held while a dictation records
        self._in_flight = 0  # dictations started and not yet delivered
        self._count_lock = threading.Lock()
        self._delivered = threading.Event()  # the last dictation's, which the next one waits for
        self._delivered.set()
        # The mic stream, kept open for a moment between dictations (see MIC_KEEP_OPEN_S).
        self._stream: sd.InputStream | None = None
        self._stream_mic: str | None = None  # the name it was opened for
        self._chunks: queue.Queue | None = None  # where audio goes while dictating
        self._close_timer: threading.Timer | None = None
        self._mic_lock = threading.Lock()

    @property
    def busy(self) -> bool:
        """A dictation is recording, or still being transcribed."""
        return self._in_flight > 0

    @property
    def recording(self) -> bool:
        return self._live.locked()

    def _cfg(self) -> dict | None:
        return _snapshot_cfg(self.get_config()) if self.get_config is not None else None

    def _use_cloud(self, cfg: dict | None) -> bool:
        return providers.route(cfg) != "offline"

    def _offline_kind(self, cfg: dict | None) -> str:
        if not cfg:
            return "parakeet"
        return engine.resolve_offline_model(cfg.get("offline_model", "auto"), cfg.get("language", "en"))

    def transcribe(self, audio: np.ndarray, language: str = "en") -> str:
        """Transcribes on the decode thread, so it never runs at the same time as a dictation."""
        cfg = self._cfg()
        kind = self._offline_kind(cfg)
        if kind == "nemotron":
            return self.executor.submit(lambda: engine.transcribe_nemotron(self._model("nemotron"), audio, language)).result()
        return self.executor.submit(lambda: engine.transcribe(self._model("parakeet"), audio, self.vocab)).result()

    @property
    def loaded(self) -> bool:
        return self.rec is not None

    @property
    def loaded_kind(self) -> str | None:
        return self._rec_kind

    def _model(self, kind: str = "parakeet", *, need_hotwords: bool | None = None):
        """The requested local model, loaded (or switched) on the decode thread."""
        want_hw = bool(self.vocab) if need_hotwords is None else need_hotwords
        if (self.rec is not None and self._rec_kind == kind
                and (kind != "parakeet" or not want_hw or self._rec_hotwords)):
            return self.rec
        t0 = time.perf_counter()
        if self.rec is not None:
            self.rec = None
            self._rec_kind = None
            self._rec_hotwords = False
            engine.unload()
            gc.collect()
        if kind == "parakeet" and want_hw:
            self.rec = engine.load_warmed(kind, self.reduce_cpu, True)
        else:
            self.rec = engine.load_warmed(kind, self.reduce_cpu)
        self._rec_kind = kind
        self._rec_hotwords = kind == "parakeet" and want_hw
        log.info("Speech model (%s) loaded in %.1f s", kind, time.perf_counter() - t0)
        return self.rec

    def unload(self):
        """Frees the local model's memory; the next local dictation loads it again while you speak.
        Queued on the decode thread, after any transcription still running."""
        def drop():
            if self.rec is None or self.busy:
                return
            self.rec = None
            self._rec_kind = None
            self._rec_hotwords = False
            engine.unload()
            gc.collect()
            log.info("Speech model unloaded to save memory")
        self.executor.submit(drop)

    def preload(self):
        """Starts loading the local model now if it was unloaded (skipped in Hybrid Cloud mode)."""
        cfg = self._cfg()
        if self._use_cloud(cfg):
            return
        want = self._offline_kind(cfg)
        need_hw = want == "parakeet" and bool(self.vocab)
        if self._rec_kind != want or (need_hw and not self._rec_hotwords):
            self.executor.submit(self._model, want)

    @property
    def hands_free(self):
        return self._active.hands_free

    @hands_free.setter
    def hands_free(self, value):
        self._active.hands_free = value

    def listen(self, hands_free=False, tag=None, *, config=None) -> bool:
        cfg = self._cfg() if config is None else _snapshot_cfg(config)
        if not self._live.acquire(blocking=False):
            return False
        # Pin the route at press time, even if a provider's cooldown expires
        # while the mic is opening or still returning digital silence.
        rec = self._active = Recording(hands_free, provider=providers.route(cfg))
        before, delivered = self._delivered, threading.Event()
        self._delivered = delivered
        with self._count_lock:
            self._in_flight += 1
        if isinstance(tag, DictationTag) and cfg:
            tag.private = cfg.get("private_mode", False)
            tag.exact = cfg.get("cleanup_style") == "exact"
            tag.learn = cfg.get("learn_fixes", True) and not tag.private and not tag.exact
            tag.save_history = cfg.get("keep_history") != "off" and not tag.private
        if rec.provider in ("gemini", "live"):
            self._net_pool.submit(gemini.default_client.preconnect, rec.cancel)
        elif rec.provider == "groq":
            self._net_pool.submit(self.client.warm_up, cfg["api_key"])
        threading.Thread(target=self._run, args=(before, delivered, tag, cfg, rec),
                         name="murmur-dictation", daemon=True).start()
        return True

    def finish(self):
        self._active.finish()

    def cancel(self):
        self._active.cancel.cancel()
        self._active.finish()

    def _run(self, before, delivered, tag, cfg, rec):
        sink = None

        def start_sink():
            nonlocal sink
            sink = self._sink(cfg, rec, tag)
            return sink

        try:
            try:
                rec.capture(self, start_sink, tail=TAIL_S, stall=MIC_STALL_S,
                            idle=HANDS_FREE_IDLE_S, maximum=MAX_DICTATION_S)
            except Exception as exc:
                log.warning("Recording failed (%s)", type(exc).__name__)
                if sink and hasattr(sink, "abort"):
                    sink.abort()
                deliver = lambda: self.on_error("The microphone is busy or unavailable. Check Settings.")
            else:
                deliver = None
            finally:
                self._live.release()
            if deliver is None:
                try:
                    deliver = self._complete(sink, cfg, tag, rec)
                except Exception as exc:
                    log.warning("Transcription failed (%s)", type(exc).__name__)
                    deliver = lambda: self.on_error("Transcription failed. Check the selected speech model.")
            before.wait()
            if rec.cancel.cancelled:
                self.on_dropped()
            else:
                deliver()
        finally:
            with self._count_lock:
                self._in_flight -= 1
            delivered.set()

    def _callback(self, indata, frames, time_info, status):
        chunks = self._chunks
        if chunks is None:
            return  # between dictations, while the stream is kept open: dropped unheard
        chunks.put(indata[:, 0].copy())

    def _new_stream(self):
        """Opens the microphone (with _mic_lock held). Devices plugged in or out since PortAudio
        started are looked for first, and if it won't open, once more after looking again."""
        refreshed = mics.refresh_if_changed()
        while True:
            try:
                device = mics.find(self.mic)
                try:
                    stream = sd.InputStream(samplerate=SR, channels=1, dtype="float32", blocksize=BLOCK,
                                            device=device, callback=self._callback, latency="low")
                except TypeError:
                    stream = sd.InputStream(samplerate=SR, channels=1, dtype="float32", blocksize=BLOCK,
                                            device=device, callback=self._callback)
                stream.start()
            except Exception:
                if refreshed or not mics.refresh():
                    raise
                refreshed = True
                log.info("The microphone wouldn't open; looked for devices again")
                continue
            self._stream, self._stream_mic = stream, self.mic
            return

    def _open_mic(self) -> queue.Queue:
        """Starts taking audio, from the stream still open after the last dictation if there is one."""
        with self._mic_lock:
            if self._close_timer:
                self._close_timer.cancel()
                self._close_timer = None
            self._chunks = queue.Queue()
            if self._stream is not None and (not self._stream.active or self._stream_mic != self.mic):
                self._close_stream()  # stopped by itself (the device was unplugged), or another mic chosen
            if self._stream is None:
                try:
                    self._new_stream()
                except Exception:
                    self._chunks = None
                    self._close_stream()
                    raise
            return self._chunks

    def _reopen_mic(self):
        """Opens the mic again, for a stream that stopped sending audio (after sleep, a driver
        reset) though it says it's running. Audio keeps going to the same queue."""
        with self._mic_lock:
            self._close_stream()
            self._new_stream()

    def _release_mic(self):
        """Stops taking audio, and closes the stream once nobody dictates for MIC_KEEP_OPEN_S."""
        with self._mic_lock:
            self._chunks = None
            self._close_timer = threading.Timer(MIC_KEEP_OPEN_S, self._close_idle)
            self._close_timer.daemon = True
            self._close_timer.start()

    def _close_idle(self):
        with self._mic_lock:
            if self._chunks is None:
                self._close_stream()

    def close(self):
        """Closes the mic now, rather than after the grace period (on quit)."""
        with self._mic_lock:
            if self._close_timer:
                self._close_timer.cancel()
            self._chunks = None
            self._close_stream()

    def _close_stream(self):
        stream, self._stream = self._stream, None
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                log.warning("Couldn't close the microphone", exc_info=True)

    @staticmethod
    def _tag_app(tag) -> str | None:
        return tag.app if isinstance(tag, DictationTag) else (tag if isinstance(tag, str) else None)

    @staticmethod
    def _friendly_app(exe: str | None) -> str | None:
        if not exe:
            return None
        base = exe[:-4] if exe.lower().endswith(".exe") else exe
        mapping = {
            "chrome": "Chrome", "msedge": "Edge", "firefox": "Firefox", "brave": "Brave",
            "code": "VS Code", "cursor": "Cursor", "windsurf": "Windsurf", "devenv": "Visual Studio",
            "idea64": "IntelliJ", "whatsapp": "WhatsApp", "discord": "Discord", "slack": "Slack",
            "telegram": "Telegram", "ms-teams": "Teams", "teams": "Teams", "outlook": "Outlook",
            "winword": "Word", "notion": "Notion", "obsidian": "Obsidian", "notepad": "Notepad",
            "windowsterminal": "Terminal", "powershell": "PowerShell", "cmd": "Command Prompt",
        }
        return mapping.get(base.lower(), base)

    def _sink(self, cfg, rec, tag):
        if rec.provider != "offline":
            app = self._friendly_app(self._tag_app(tag))
            sink = providers.CloudSession(cfg, self.client, self._net_pool, rec.cancel,
                                          self._local_fallback_transcribe, provider=rec.provider, app=app)
            if isinstance(tag, DictationTag) and not tag.exact:
                sink.context = tag.context_future
                sink.on_edit = self.on_voice_edit
            return sink
        kind = self._offline_kind(cfg)
        need_hw = kind == "parakeet" and bool(self.vocab)
        if self._rec_kind != kind or (need_hw and not self._rec_hotwords):
            self.executor.submit(self._model, kind)
        if kind == "nemotron":
            return OnlineSession(self.executor, lambda: engine.NemotronStream(
                self._model("nemotron"), language=cfg.get("language", "en")))
        vocab = self.vocab
        return Session(lambda audio: engine.tokens(self._model("parakeet"), audio, vocab), self.executor)

    def _local_fallback_transcribe(self, audio, cfg):
        language = cfg.get("language", "en")
        if self._offline_kind(cfg) == "nemotron" and engine.is_nemotron_installed():
            raw = self.executor.submit(lambda: engine.transcribe_nemotron(self._model("nemotron"), audio, language)).result()
            return raw, "Nemotron 3.5"
        if not engine.is_model_installed() or language in ("hi", "hinglish"):
            raise FileNotFoundError("No compatible offline speech model installed")
        vocab = vocabulary.Vocabulary(vocabulary.terms(cfg))
        need_hw = bool(vocab)
        if len(audio) <= MAX_OPEN_S * SR:
            return self.executor.submit(
                lambda: engine.transcribe(self._model("parakeet", need_hotwords=need_hw), audio, vocab)
            ).result(), "Parakeet v2"
        session = Session(lambda a: engine.tokens(self._model("parakeet", need_hotwords=need_hw), a, vocab), self.executor)
        for start in range(0, len(audio), BLOCK):
            session.add(audio[start:start + BLOCK])
        return session.text(), "Parakeet v2"

    def _complete(self, sink, cfg, tag, rec):
        silent = rec.samples >= SILENT_MIN_S * SR and rec.peak < SILENT_DB
        if rec.cancel.cancelled or silent or not rec.samples:
            if hasattr(sink, "abort"):
                sink.abort()
            if rec.stalled:
                return lambda: self.on_error("The microphone isn't sending any sound. Is it still connected?")
            return self.on_silent if silent else lambda: self.on_error("No audio received")
        audio_ms = rec.samples * 1000 // SR
        if sink is None:  # A short, entirely muted press. No recognizer to finish.
            return lambda: self.on_done("", audio_ms, int((time.perf_counter() - rec.released) * 1000), tag)
        if isinstance(sink, providers.CloudSession):
            app = self._tag_app(tag)
            try:
                result = sink.finish(self._friendly_app(app))
            except Exception as err:
                if rec.cancel.cancelled:
                    return self.on_dropped
                log.warning("Cloud transcription failed (%s)", type(err).__name__)
                if (not sink.selection and cfg.get("keep_history") != "off" and
                        not cfg.get("private_mode") and app != "Murmur"):
                    if retry_cache.save_segments(sink.segments, audio_ms, app, cfg):
                        self.on_retry_changed()
                msg = "Voice edit failed. Selection unchanged." if sink.selection else "Cloud transcription failed."
                if "getaddrinfo" in str(err).lower():
                    msg = "No internet connection"
                if getattr(err, "code", 0) == 429:
                    msg = "Request limit reached. Try again shortly."
                return lambda: self.on_error(msg)
            if isinstance(tag, DictationTag):
                tag.selected_text = sink.selection
                tag.replace_selection = result.edit
        else:
            raw = sink.text()
            text = pipeline.process(raw, cfg, cfg.get("language", "en")) if cfg else self.tidy(raw)
            model = "Nemotron 3.5" if isinstance(sink, OnlineSession) else "Parakeet v2"
            result = providers.Result(text, "Offline · " + model, "Offline")
        if isinstance(tag, DictationTag):
            tag.source_label, tag.short_source = result.label, result.source
            tag.released = rec.released
        log.info("%s transcribed %d ms audio", result.label, audio_ms)
        return lambda: self.on_done(result.text, audio_ms, int((time.perf_counter() - rec.released) * 1000), tag)
