import threading
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest

from murmur import dictation
from murmur.dictation import SR, Session

FRAME = SR // 20  # 50 ms, like the mic
WORD_S = 0.25


def words(seconds):
    return int(round(seconds / WORD_S))


def speech(secs):
    """Words: 0.2 s of tone (about -23 dB), then a 0.05 s gap."""
    word = np.concatenate([0.1 * np.sin(2 * np.pi * 220 * np.arange(int(0.2 * SR)) / SR),
                           np.zeros(int(0.05 * SR))]).astype(np.float32)
    return np.tile(word, words(secs))


def quiet(secs):
    return np.zeros(int(secs * SR), np.float32)


@pytest.fixture
def run():
    """Feeds audio to a Session frame by frame. The fake model hears a word wherever a tone
    starts, reported at that time, and records how much audio each call got."""
    calls = []

    def decode(audio):
        calls.append(len(audio) / SR)
        step = SR // 100  # 10 ms
        loud = [np.abs(audio[i:i + step]).max() > 0.001 for i in range(0, len(audio), step)]
        return [(" w", i * step / SR) for i, on in enumerate(loud) if on and (i == 0 or not loud[i - 1])]

    ex = ThreadPoolExecutor(max_workers=1)
    session = Session(decode, ex)

    def feed(*parts):
        audio = np.concatenate(parts)
        for i in range(0, len(audio), FRAME):
            session.add(audio[i:i + FRAME])
            # Let background work (guesses and finished pieces) finish, like real time would;
            # otherwise a piece may still be decoding when the test looks at `calls`.
            for f in session.pieces + ([session.guess[1]] if session.guess else []):
                f.result()
        return session

    yield feed, calls
    ex.shutdown()


def test_short_dictation_is_one_transcription(run):
    feed, calls = run
    s = feed(speech(3))
    assert s.text().split() == ["w"] * words(3)
    assert calls == [pytest.approx(3.0)]


def test_pause_before_stopping_uses_background_result(run):
    feed, calls = run
    s = feed(speech(2), quiet(0.5))
    assert len(calls) == 1
    assert s.text().split() == ["w"] * words(2)
    assert len(calls) == 1  # nothing left to do after stopping


def test_speaking_after_the_pause_transcribes_again(run):
    feed, calls = run
    s = feed(speech(2), quiet(0.5), speech(1))
    assert s.text().split() == ["w"] * words(3)
    assert calls[-1] == pytest.approx(3.5)


def test_long_dictation_is_finished_in_pieces_without_losing_or_repeating_words(run):
    feed, calls = run
    s = feed(speech(6), quiet(0.5), speech(6), quiet(0.5), speech(4))
    assert len(s.pieces) == 2
    assert s.text().split() == ["w"] * words(16)
    # After stopping, only the open tail (plus context) is transcribed, not all 17 seconds.
    assert calls[-1] < 7


def test_pieces_hear_context_either_side_of_the_cut(run):
    feed, calls = run
    s = feed(speech(6), quiet(0.5), speech(3))
    cut = s.done_until / SR
    assert 6.0 < cut < 6.5  # inside the pause
    # The piece was transcribed with audio past the cut, and the rest starts before it.
    assert any(c == pytest.approx(cut + dictation.LOOKAHEAD_S, abs=0.06) for c in calls)
    assert s.text().split() == ["w"] * words(9)
    assert calls[-1] == pytest.approx(9.5 - (cut - dictation.CONTEXT_S), abs=0.1)


def test_no_pause_is_cut_at_the_maximum(run):
    feed, calls = run
    s = feed(speech(dictation.MAX_OPEN_S + 3))
    assert len(s.pieces) == 1
    assert len(s.text().split()) == pytest.approx(words(dictation.MAX_OPEN_S + 3), abs=1)


def test_quiet_microphone_is_still_transcribed_and_never_cut_at_pauses(run):
    feed, calls = run
    s = feed(speech(8) * 0.02)  # below the voice threshold throughout
    assert s.guess is None and not s.pieces
    s.text()
    assert calls == [pytest.approx(8.0)]


def room(secs, db=-55.0):
    """Mic noise in a quiet room: well below speech, well above digital silence."""
    rng = np.random.default_rng(0)
    return (rng.standard_normal(int(secs * SR)) * 10 ** (db / 20)).astype(np.float32)


def test_digital_silence_is_told_apart_from_a_quiet_room(run):
    feed, calls = run
    assert feed(quiet(2)).silent
    assert not Session(None, None).silent  # nothing recorded yet


def test_quiet_room_and_short_silence_are_not_silent(run):
    feed, calls = run
    assert not feed(room(2)).silent
    s = Session(None, None)
    for _ in range(10):
        s.add(quiet(0.05))
    assert not s.silent  # too short to judge


def fake_decode(audio):
    """Like the fake model in `run` (a word wherever a tone starts), deaf to room noise."""
    step = SR // 100
    loud = [np.abs(audio[i:i + step]).max() > 0.05 for i in range(0, len(audio), step)]
    return [(" w", i * step / SR) for i, on in enumerate(loud) if on and (i == 0 or not loud[i - 1])]


class FakeMic:
    """Stands in for sd.InputStream: plays `audio` into the callback as fast as it's taken, and
    more with play()."""

    def __init__(self, audio):
        self.audio = audio
        self.played = threading.Event()
        self.active = False
        self.opened = 0

    def __call__(self, samplerate, channels, dtype, blocksize, device, callback):
        self.opened += 1
        self.blocksize, self.callback = blocksize, callback
        return self

    def start(self):
        self.active = True
        self.play(self.audio)

    def play(self, audio):
        self.played.clear()

        def run():
            for i in range(0, len(audio), self.blocksize):
                if not self.active:
                    break
                block = audio[i:i + self.blocksize]
                self.callback(block.reshape(-1, 1), len(block), None, None)
            self.played.set()

        threading.Thread(target=run, daemon=True).start()

    def stop(self):
        self.active = False

    def close(self):
        pass


@pytest.fixture
def mic(monkeypatch):
    """A Dictation on a fake mic and model: (dictation, results, play(audio) -> FakeMic)."""
    monkeypatch.setattr(dictation.engine, "tokens", lambda rec, audio, vocab=None: fake_decode(audio))
    # No restarting the real audio system (and no real device lookups) for fake mics.
    monkeypatch.setattr(dictation.mics, "refresh", lambda: False)
    monkeypatch.setattr(dictation.mics, "refresh_if_changed", lambda: False)
    monkeypatch.setattr(dictation.mics, "find", lambda name: None)
    results = {}
    ended = threading.Event()

    def end(kind, *args):
        results[kind] = args
        ended.set()

    # A stand-in model: engine.tokens is faked, and None would mean "unloaded", which loads the
    # real model (not on GitHub's machines).
    d = dictation.Dictation(
        "model", on_done=lambda *a: end("done", *a), on_error=lambda *a: end("error", *a),
        on_silent=lambda: end("silent"),
    )
    d.ended = ended

    def play(audio) -> FakeMic:
        fake = FakeMic(audio)
        monkeypatch.setattr(dictation.sd, "InputStream", fake)
        return fake

    yield d, results, play
    d.close()
    d.executor.shutdown()


def test_silent_microphone_is_reported_instead_of_transcribed(mic):
    d, results, play = mic
    fake = play(quiet(2))
    d.listen()
    assert fake.played.wait(5)
    d.finish()
    assert d.ended.wait(5)
    assert list(results) == ["silent"]


def test_muted_input_does_not_wake_an_unloaded_model(mic, monkeypatch):
    d, results, play = mic
    d.unload()
    d.executor.submit(lambda: None).result()
    loads = []
    monkeypatch.setattr(dictation.engine, "load_warmed", lambda *args: loads.append(args))
    dictate(d, results, play(quiet(21)))
    assert list(results) == ["silent"] and not loads


def test_meter_and_recognizer_share_one_level_read_per_block(mic, monkeypatch):
    from murmur import recording

    d, results, play = mic
    reads, levels = [], []
    original = recording.db

    def measure(frame):
        reads.append(len(frame))
        return original(frame)

    monkeypatch.setattr(dictation, "db", measure)
    monkeypatch.setattr(recording, "db", measure)
    d.on_level = levels.append
    dictate(d, results, play(np.concatenate([quiet(1), speech(1)])))
    assert len(reads) == len(levels) == 40
    assert min(levels) == 0 and max(levels) > 0.5
    assert results["done"][0].split() == ["w"] * words(1)
    assert results["done"][1] == 2000


@pytest.mark.parametrize("blocks, expected", [(0, 0.2), (2, 0.2), (3, 0.05), (6, 0.05), (7, 0)])
def test_quick_stop_only_after_a_pause(blocks, expected):
    from murmur.recording import stop_tail

    assert stop_tail(blocks * FRAME, dictation.TAIL_S) == expected


def test_quiet_room_is_transcribed_as_usual(mic):
    d, results, play = mic
    fake = play(np.concatenate([room(0.5), speech(1) + room(1), room(0.5)]))
    d.listen()
    assert fake.played.wait(5)
    d.finish()
    assert d.ended.wait(5)
    text, audio_ms, *_ = results["done"]
    assert text and audio_ms == 2000


def test_pauses_are_heard_in_a_noisy_room():
    """Room noise above VOICE_DB (a fan): pauses are still found, as quiet relative to the room."""
    noise_db = dictation.VOICE_DB + 5
    audio = np.concatenate([speech(6), quiet(0.5), speech(6), quiet(0.5), speech(4)])
    audio = audio + room(len(audio) / SR, noise_db)
    with ThreadPoolExecutor(max_workers=1) as ex:
        s = Session(fake_decode, ex)
        for i in range(0, len(audio), FRAME):
            s.add(audio[i:i + FRAME])
        assert s.noise_db == pytest.approx(noise_db, abs=1.5)
        assert len(s.pieces) == 2
        assert s.text().split() == ["w"] * words(16)


def test_a_headset_that_gates_its_noise_still_has_its_speech_heard():
    """Digital silence between words is the quietest frame there is: VOICE_DB decides."""
    s = Session(None, None)
    for i in range(0, len(speech(2)), FRAME):
        s.add(speech(2)[i:i + FRAME])
    assert s.voice_db == dictation.VOICE_DB
    assert s.last_voice > 0


@pytest.mark.parametrize("noise_db", [-55, dictation.VOICE_DB + 5])
def test_hands_free_finishes_by_itself_after_a_minute_without_speech(mic, noise_db):
    d, results, play = mic
    stopped = threading.Event()
    d.on_auto_stop = stopped.set
    idle = dictation.HANDS_FREE_IDLE_S
    play(np.concatenate([speech(2), room(idle + 5, noise_db)]))
    d.listen(hands_free=True)
    assert stopped.wait(10)  # nobody called finish()
    assert d.ended.wait(5)
    text, audio_ms, *_ = results["done"]
    assert text  # delivered, not thrown away
    assert audio_ms >= (2 + idle) * 1000


def test_hands_free_keeps_listening_while_there_is_speech(mic):
    d, results, play = mic
    stopped = threading.Event()
    d.on_auto_stop = stopped.set
    gap = dictation.HANDS_FREE_IDLE_S - 10
    fake = play(np.concatenate([speech(1), room(gap), speech(1), room(gap)]))
    d.listen(hands_free=True)
    assert fake.played.wait(10)
    assert not d.ended.wait(0.3) and not stopped.is_set()
    d.finish()
    assert d.ended.wait(5) and "done" in results


def dictate(d, results, fake, audio=None):
    """One dictation: plays `audio` (or what the fake mic starts with), stops, waits for the end."""
    d.ended.clear()
    results.clear()
    d.listen()
    if audio is not None:
        deadline = time.monotonic() + 5
        while d._chunks is None and time.monotonic() < deadline:  # until it takes audio
            time.sleep(0.001)
        fake.play(audio)
    assert fake.played.wait(5)
    d.finish()
    assert d.ended.wait(5)


def test_what_was_said_is_never_logged(mic, monkeypatch, caplog):
    canary = "Zanzibarquokka"
    monkeypatch.setattr(dictation.engine, "tokens",
                        lambda rec, audio, vocab=None: [(f" {canary}", t) for _, t in fake_decode(audio)])
    d, results, play = mic
    caplog.set_level("DEBUG")
    fake = play(np.concatenate([speech(6), quiet(0.5), speech(3)]))  # in pieces, which log too
    d.listen()
    assert fake.played.wait(5)
    d.finish()
    assert d.ended.wait(5)
    assert canary in results["done"][0]
    assert caplog.records and canary.lower() not in caplog.text.lower()


def test_back_to_back_dictations_reuse_the_open_mic_and_ignore_audio_between(mic):
    d, results, play = mic
    fake = play(speech(1))
    dictate(d, results, fake)
    assert results["done"][1] == 1000
    fake.play(speech(3))  # said between dictations: dropped
    assert fake.played.wait(5)
    dictate(d, results, fake, speech(2))
    assert fake.opened == 1 and fake.active
    assert results["done"][1] == 2000


def test_mic_closes_after_the_grace_period(mic, monkeypatch):
    monkeypatch.setattr(dictation, "MIC_KEEP_OPEN_S", 0.1)
    d, results, play = mic
    fake = play(speech(1))
    dictate(d, results, fake)
    time.sleep(0.3)
    assert not fake.active and d._stream is None
    fake = play(speech(1))
    dictate(d, results, fake)  # opens a new one
    assert fake.opened == 1 and "done" in results


def test_holding_the_hotkey_never_finishes_by_itself(mic):
    d, results, play = mic
    stopped = threading.Event()
    d.on_auto_stop = stopped.set
    fake = play(np.concatenate([speech(1), room(dictation.HANDS_FREE_IDLE_S + 5)]))
    d.listen()
    assert fake.played.wait(10)
    assert not d.ended.wait(0.3) and not stopped.is_set()
    d.cancel()


def test_cut_pause_shortens_as_the_open_stretch_grows():
    assert dictation.cut_pause(dictation.CUT_AFTER_S) == pytest.approx(dictation.CUT_PAUSE_S)
    middle = dictation.cut_pause(dictation.CUT_AFTER_S + dictation.CUT_SHORTEN_S / 2)
    assert dictation.CUT_PAUSE_MIN_S < middle < dictation.CUT_PAUSE_S
    assert dictation.cut_pause(dictation.MAX_OPEN_S) == pytest.approx(dictation.CUT_PAUSE_MIN_S)


@pytest.mark.parametrize("pieces, text", [
    ([" observed Phebe,", ", turning away."], " observed Phebe, turning away."),
    ([" It is done.", ". Next one."], " It is done. Next one."),
    ([" Hello,", " world."], " Hello, world."),
    ([" Wait", ", what?"], " Wait, what?"),  # a comma only after the cut is kept
    # Different marks either side: the later piece's, which decided the capital after it...
    ([" observed Phebe,", ". Turning away."], " observed Phebe. Turning away."),
    ([" It is done.", ", and then some."], " It is done, and then some."),
    # ...but a question isn't turned into a statement.
    ([" Is it done?", ". Yes."], " Is it done? Yes."),
])
def test_pieces_join_without_doubled_punctuation(pieces, text):
    assert dictation.join(pieces) == text


def test_an_unloaded_model_loads_again_when_needed(monkeypatch):
    loads = []
    monkeypatch.setattr(dictation.engine, "load", lambda num_threads: loads.append(num_threads) or "model")
    monkeypatch.setattr(dictation.engine, "transcribe", lambda rec, audio, vocab=None: f"{rec} heard {len(audio)}")
    monkeypatch.setattr(dictation.engine, "unload", lambda: None)
    d = dictation.Dictation("model")
    assert d.transcribe(np.zeros(10, np.float32)) == "model heard 10" and not loads
    d.unload()
    d.executor.submit(lambda: None).result()  # unloading is queued on the decode thread
    assert not d.loaded
    assert d.transcribe(np.zeros(10, np.float32)) == "model heard 10"
    assert loads == [4] and d.loaded


# Cuts: each piece keeps whole words, by when each began, with the punctuation after them.

def cut_session(tokens, total_s):
    """A Session over `total_s` of audio whose decode hears `tokens` (absolute times)."""
    def decode(audio):
        offset = total_s - len(audio) / SR
        return [(tok, t - offset) for tok, t in tokens if t >= offset]
    ex = ThreadPoolExecutor(max_workers=1)
    s = Session(decode, ex)
    s.frames, s.samples = [quiet(total_s)], int(total_s * SR)
    return s, ex


def pieces_at(tokens, total_s, cut_s):
    s, ex = cut_session(tokens, total_s)
    first = s._transcribe(int(cut_s * SR)).result()
    s.done_until = int(cut_s * SR)
    rest = s._transcribe(float("inf")).result()
    ex.shutdown()
    return first, rest


def test_a_mark_heard_after_the_cut_stays_with_its_word():
    tokens = [(" Any", 3.0), (" memory", 4.8), ("?", 5.2), (" Also", 5.5), (" this", 5.8), (".", 6.0)]
    first, rest = pieces_at(tokens, 7.0, 5.1)
    assert (first, rest) == (" Any memory?", " Also this.")


def test_a_word_split_by_the_cut_goes_in_one_piece_only():
    tokens = [(" this", 4.5), (" spr", 4.9), ("int", 5.15), (".", 5.3), (" Next", 5.6)]
    first, rest = pieces_at(tokens, 7.0, 5.1)
    assert dictation.join([first, rest]) == " this sprint. Next"


@pytest.mark.parametrize("pieces, text", [
    ([" the whole file.", " every time"], " the whole file. Every time"),  # a new sentence: capital
    ([" he said,", " That works."], " he said, that works."),  # carried on: no capital
    ([" he said,", " Rohit agreed."], " he said, Rohit agreed."),  # a name keeps it
    ([" he said,", " I agree."], " he said, I agree."),
    ([" it said", " NASA."], " it said NASA."),
])
def test_the_first_word_after_a_cut_agrees_with_the_punctuation_before_it(pieces, text):
    assert dictation.join(pieces) == text


def tone(secs, db):
    """A steady tone this loud (RMS dB)."""
    t = np.arange(int(secs * SR)) / SR
    return (10 ** (db / 20) * np.sqrt(2) * np.sin(2 * np.pi * 220 * t)).astype(np.float32)


def test_a_softly_spoken_last_word_isnt_taken_for_the_pause():
    """Speech trailing off into a quieter last word, in a room with a fan: the word stays speech
    (so the background result from before it isn't used at the stop, which lost "think" from
    "let me know what you think")."""
    noise_db = dictation.VOICE_DB + 2  # speech must beat this room by NOISE_MARGIN_DB: -33 dB
    soft_db = noise_db + dictation.NOISE_MARGIN_DB - 3  # under that, within HOLD_DB of it
    audio = np.concatenate([quiet(1), tone(1.5, -23), tone(0.5, soft_db), quiet(0.5)])
    audio = audio + room(len(audio) / SR, noise_db)
    with ThreadPoolExecutor(max_workers=1) as ex:
        s = Session(lambda a: [], ex)
        for i in range(0, len(audio), FRAME):
            s.add(audio[i:i + FRAME])
    assert s.last_voice / SR >= 2.5 + 0.4  # into the soft word, not stopping at 2.5 s


# Overlapping dictations: a press right after a release starts recording at once, while the last
# one is still transcribed; they're delivered in order, each with its own tag.

def test_a_dictation_can_start_while_the_last_is_transcribed(mic, monkeypatch):
    d, results, play = mic
    slow = threading.Event()
    done = []
    d.on_done = lambda text, audio_ms, latency_ms, tag: done.append(tag)

    def decode(rec, audio, vocab=None):
        slow.wait(5)  # the first dictation's transcription takes its time
        return fake_decode(audio)
    monkeypatch.setattr(dictation.engine, "tokens", decode)
    fake = play(speech(1))
    assert d.listen(tag="first")
    assert fake.played.wait(5)
    d.finish()
    deadline = time.monotonic() + 5
    while d.recording and time.monotonic() < deadline:
        time.sleep(0.005)
    assert not d.recording and d.busy  # recorded, still being transcribed
    assert d.listen(tag="second")  # not turned away
    fake.play(speech(1))
    assert fake.played.wait(5)
    d.finish()
    slow.set()
    deadline = time.monotonic() + 5
    while d.busy and time.monotonic() < deadline:
        time.sleep(0.005)
    assert done == ["first", "second"]


def test_a_cancelled_dictation_still_ends_with_a_callback(mic):
    d, results, play = mic
    dropped = threading.Event()
    d.on_dropped = dropped.set
    fake = play(speech(1))
    d.listen()
    assert fake.played.wait(5)
    d.cancel()
    assert dropped.wait(5) and "done" not in results


class StallingMic(FakeMic):
    """Plays its audio, then goes quiet without saying so (a stream stalled by sleep)."""

    def start(self):
        self.active = True
        if self.opened == 1:
            self.play(self.audio)  # the first stream plays, then stalls; the next one works


def test_a_stalled_mic_is_opened_again(mic, monkeypatch):
    d, results, play = mic
    fake = StallingMic(speech(1))
    monkeypatch.setattr(dictation.sd, "InputStream", fake)
    monkeypatch.setattr(dictation, "MIC_STALL_S", 0.3)
    d.listen()
    assert fake.played.wait(5)
    deadline = time.monotonic() + 5
    while fake.opened < 2 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert fake.opened == 2  # it opened the mic again
    fake.play(speech(1))
    assert fake.played.wait(5)
    d.finish()
    assert d.ended.wait(5) and results["done"][1] >= 2000


class DeadMic(FakeMic):
    def start(self):
        self.active = True  # running, it says; nothing ever comes


def test_a_mic_that_sends_nothing_is_reported(mic, monkeypatch):
    d, results, play = mic
    fake = DeadMic(speech(1))
    monkeypatch.setattr(dictation.sd, "InputStream", fake)
    monkeypatch.setattr(dictation, "MIC_STALL_S", 0.2)
    d.listen()
    assert d.ended.wait(5)  # it gave up by itself
    assert "isn't sending any sound" in results["error"][0] and fake.opened == 2


def test_a_long_dictation_keeps_only_the_audio_it_still_needs(run):
    feed, calls = run
    s = feed(*([speech(6), quiet(0.5)] * 5), speech(3))
    assert len(s.pieces) >= 4
    kept = sum(len(f) for f in s.frames) / SR
    assert kept < 10  # the open stretch and the context before it, not all 35 s
    assert s.text().split() == ["w"] * words(33)


# Waiting less after the release.

def test_a_pause_before_the_release_doesnt_cut_a_needless_piece(run):
    """Long speech, then a pause before letting go: the background result covers it all, so the
    pause isn't cut (that made the text wait for a new piece and another decode)."""
    feed, calls = run
    s = feed(speech(10), quiet(2))
    assert not s.pieces and len(calls) == 1
    assert s.text().split() == ["w"] * words(10)
    assert len(calls) == 1  # nothing left to do after the release


def test_a_cut_that_waited_hears_only_its_lookahead(run):
    feed, calls = run
    s = feed(speech(10), quiet(3), speech(2))  # the cut waits out the pause, then happens
    assert len(s.pieces) == 1
    # The first piece: from the start to its cut, plus the lookahead; not the whole pause after.
    assert calls[1] == pytest.approx(s.done_until / SR + dictation.LOOKAHEAD_S, abs=0.06)
    assert s.text().split() == ["w"] * words(12)


def test_speech_that_ended_just_before_the_release_is_transcribed_at_once(run):
    feed, calls = run
    s = feed(speech(1), quiet(0.15))  # too soon after the speech for a background guess
    assert s.guess is None
    s.stopping()  # the release
    assert s.guess is not None and len(calls) == 1
    assert s.text().split() == ["w"] * words(1)
    assert len(calls) == 1


def test_the_wait_is_counted_from_the_release(mic):
    d, results, play = mic
    fake = play(speech(1))
    d.listen()
    assert fake.played.wait(5)
    d.finish()
    assert d.ended.wait(5)
    assert results["done"][2] >= dictation.TAIL_S * 1000 - 20  # the tail is part of the wait
