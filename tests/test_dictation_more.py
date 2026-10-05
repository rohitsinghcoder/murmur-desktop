"""Dictation's error and cancel paths and Session's edges, on a fake mic and model (no audio
device, no speech model)."""
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest

from murmur import dictation
from murmur.dictation import SR, Session

FRAME = SR // 20


def speech(secs):
    word = np.concatenate([0.1 * np.sin(2 * np.pi * 220 * np.arange(int(0.2 * SR)) / SR),
                           np.zeros(int(0.05 * SR))]).astype(np.float32)
    return np.tile(word, int(round(secs / 0.25)))


def fake_decode(audio):
    step = SR // 100
    loud = [np.abs(audio[i:i + step]).max() > 0.05 for i in range(0, len(audio), step)]
    return [(" w", i * step / SR) for i, on in enumerate(loud) if on and (i == 0 or not loud[i - 1])]


class Mic:
    """sd.InputStream stand-in that plays `audio` once started; `fail` makes opening it raise."""

    def __init__(self, audio=None, fail=None):
        self.audio, self.fail = audio if audio is not None else np.zeros(0, np.float32), fail
        self.active, self.opened, self.closed = False, 0, 0
        self.played = threading.Event()

    def __call__(self, samplerate, channels, dtype, blocksize, device, callback):
        if self.fail:
            raise self.fail
        self.opened += 1
        self.blocksize, self.callback = blocksize, callback
        return self

    def start(self):
        self.active = True

        def run():
            for i in range(0, len(self.audio), self.blocksize):
                if not self.active:
                    break
                block = self.audio[i:i + self.blocksize]
                self.callback(block.reshape(-1, 1), len(block), None, None)
            self.played.set()
        threading.Thread(target=run, daemon=True).start()

    def stop(self):
        self.active = False

    def close(self):
        self.closed += 1


@pytest.fixture
def d(monkeypatch):
    monkeypatch.setattr(dictation.engine, "tokens", lambda rec, audio, vocab=None: fake_decode(audio))
    # No restarting the real audio system (and no real device lookups) for fake mics.
    monkeypatch.setattr(dictation.mics, "refresh", lambda: False)
    monkeypatch.setattr(dictation.mics, "refresh_if_changed", lambda: False)
    monkeypatch.setattr(dictation.mics, "find", lambda name: None)
    results, ended = [], threading.Event()

    def end(kind, *args):
        results.append((kind, args))
        ended.set()

    dic = dictation.Dictation("model", on_done=lambda *a: end("done", *a), on_error=lambda *a: end("error", *a),
                              on_silent=lambda: end("silent"))
    dic.results, dic.ended = results, ended
    yield dic
    dic.close()
    dic.executor.shutdown()


def idle(dic, timeout=5.0):
    deadline = time.monotonic() + timeout
    while dic.busy and time.monotonic() < deadline:
        time.sleep(0.005)
    return not dic.busy


def test_a_mic_that_wont_open_is_reported_and_the_next_dictation_can_start(d, monkeypatch):
    monkeypatch.setattr(dictation.sd, "InputStream", Mic(fail=OSError("Device unavailable")))
    assert d.listen()
    assert d.ended.wait(5) and idle(d)
    kind, (message,) = d.results[0]
    assert kind == "error" and message.startswith("The microphone is busy or unavailable")
    assert d._stream is None and d._chunks is None
    mic = Mic(speech(1))
    monkeypatch.setattr(dictation.sd, "InputStream", mic)
    d.ended.clear()
    assert d.listen()
    assert mic.played.wait(5)
    d.finish()
    assert d.ended.wait(5) and d.results[-1][0] == "done"


def test_cancel_throws_the_dictation_away(d, monkeypatch):
    mic = Mic(speech(1))
    monkeypatch.setattr(dictation.sd, "InputStream", mic)
    assert d.listen()
    assert mic.played.wait(5)
    d.cancel()
    assert idle(d)
    assert d.results == []


def test_only_one_dictation_at_a_time(d, monkeypatch):
    monkeypatch.setattr(dictation.sd, "InputStream", Mic(speech(1)))
    assert d.listen()
    assert not d.listen()  # still running
    d.cancel()
    assert idle(d)


def test_a_stream_that_stopped_by_itself_is_opened_again(d, monkeypatch):
    mic = Mic(speech(1))
    monkeypatch.setattr(dictation.sd, "InputStream", mic)
    d.listen()
    assert mic.played.wait(5)
    d.finish()
    assert d.ended.wait(5)
    mic.active = False  # unplugged while kept open between dictations
    mic2 = Mic(speech(1))
    monkeypatch.setattr(dictation.sd, "InputStream", mic2)
    d.ended.clear()
    d.listen()
    assert mic2.played.wait(5)
    d.finish()
    assert d.ended.wait(5)
    assert mic.closed == 1 and mic2.opened == 1 and d.results[-1][0] == "done"


def test_unloading_waits_for_a_running_dictation(d, monkeypatch):
    monkeypatch.setattr(dictation.sd, "InputStream", Mic(speech(1)))
    unloaded = []
    monkeypatch.setattr(dictation.engine, "unload", lambda: unloaded.append(1))
    d.listen()
    d.unload()  # queued on the decode thread while the dictation holds the lock
    d.executor.submit(lambda: None).result()
    assert d.loaded and not unloaded
    d.cancel()
    assert idle(d)


@pytest.fixture
def session():
    ex = ThreadPoolExecutor(max_workers=1)
    yield lambda decode=fake_decode: Session(decode, ex)
    ex.shutdown()


def feed(s, audio):
    for i in range(0, len(audio), FRAME):
        s.add(audio[i:i + FRAME])
        for f in s.pieces + ([s.guess[1]] if s.guess else []):
            f.result()


def test_nothing_recorded_is_no_text(session):
    s = session()
    assert s.text() == ""
    assert not s.silent


def test_a_decoder_error_reaches_the_dictation(session):
    def broken(audio):
        raise RuntimeError("onnx went away")
    s = session(broken)
    for i in range(0, len(speech(1)), FRAME):
        s.add(speech(1)[i:i + FRAME])
    with pytest.raises(RuntimeError):
        s.text()  # Dictation._run turns this into on_error("Dictation failed: ...")


def test_words_said_after_the_background_guess_are_not_lost(session):
    s = session()
    feed(s, np.concatenate([speech(2), np.zeros(int(0.5 * SR), np.float32), speech(0.5)]))
    assert s.guess is not None and s.last_voice > s.guess[0]
    assert s.text().split() == ["w"] * 10


@pytest.mark.parametrize("pieces, text", [
    ([], ""),
    ([" Hello."], " Hello."),
    ([" Hello.", ""], " Hello."),
    (["", " Hello."], " Hello."),
    ([" Wait.", " . Then"], " Wait. Then"),  # a mark after the cut's space
    ([" 3.", "5 kg"], " 3.5 kg"),  # digits around a cut aren't marks
])
def test_join_edges(pieces, text):
    assert dictation.join(pieces) == text


def test_levels():
    assert dictation.level(np.zeros(800, np.float32)) == 0.0
    assert dictation.level(np.full(800, 0.5, np.float32)) == 1.0
    assert dictation.db(np.zeros(0, np.float32)) == pytest.approx(-120.0)
