"""Integration tests for Hybrid Cloud dictation, Voice-Edit, offline fallback, Nemotron 3.5,
multilingual pipeline, history source tags, and new settings validation."""
import os
import threading
from concurrent.futures import Future

import numpy as np
import pytest

from murmur import dictation, engine, groq_client, history, pipeline, retry_cache, settings, spacing
from murmur.dictation import SR, DictationTag


def _speech(secs: float = 1.2) -> np.ndarray:
    t = np.arange(int(secs * SR), dtype=np.float32) / SR
    return (0.2 * np.sin(2 * np.pi * 240.0 * t)).astype(np.float32)


class _FakeMic:
    def __init__(self, audio: np.ndarray):
        self.audio = audio
        self.active = False
        self.played = threading.Event()

    def __call__(self, samplerate, channels, dtype, blocksize, device, callback):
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
        self.active = False


def _setup_mic(monkeypatch, audio):
    mic = _FakeMic(audio)
    monkeypatch.setattr(dictation.sd, "InputStream", mic)
    monkeypatch.setattr(dictation.mics, "refresh", lambda: False)
    monkeypatch.setattr(dictation.mics, "refresh_if_changed", lambda: False)
    monkeypatch.setattr(dictation.mics, "find", lambda name: None)
    return mic


def test_hybrid_cloud_dictation_with_smart_cleanup_and_user_rules(monkeypatch, tmp_path):
    monkeypatch.setattr(retry_cache, "WAV_FILE", tmp_path / "last_failed.wav")
    monkeypatch.setattr(retry_cache, "META_FILE", tmp_path / "last_failed.json")
    mic = _setup_mic(monkeypatch, _speech(1.2))
    client = groq_client.GroqClient()
    monkeypatch.setattr(client, "warm_up", lambda key: None)
    monkeypatch.setattr(
        client,
        "transcribe_audio",
        lambda **kw: groq_client.SttResult(text="um send this to rohid my email", model=groq_client.STT_MODEL_ACCURATE, ms=180),
    )
    monkeypatch.setattr(
        client,
        "clean_transcript",
        lambda **kw: groq_client.CleanupResult(text="Send this to rohid, my email.", model=groq_client.LLM_MODEL_PRIMARY, ms=95),
    )

    cfg = {
        **settings.DEFAULTS,
        "engine_mode": "hybrid",
        "cleanup_style": "smart",
        "api_key": "gsk_test_key",
        "dictionary": [["rohid", "Rohit"]],
        "snippets": [["my email", "rohit@example.com"]],
    }
    out, ended = [], threading.Event()
    d = dictation.Dictation(
        None,
        on_done=lambda *a: (out.append(("done", a)), ended.set()),
        on_error=lambda *a: (out.append(("error", a)), ended.set()),
        get_config=lambda: cfg,
        client=client,
    )
    tag = DictationTag(app="WhatsApp.exe")
    assert d.listen(tag=tag)
    assert mic.played.wait(5)
    d.finish()
    assert ended.wait(5)
    d.close()
    d.executor.shutdown()

    assert out[0][0] == "done"
    text, audio_ms, _, delivered_tag = out[0][1]
    assert text == "Send this to Rohit, rohit@example.com."
    assert audio_ms >= 1000
    assert delivered_tag.short_source == "Cloud"
    assert "Whisper v3" in delivered_tag.source_label and "Smart" in delivered_tag.source_label
    assert not delivered_tag.replace_selection


def test_hybrid_cloud_voice_edit_sets_violet_signal_and_replace_selection(monkeypatch):
    mic = _setup_mic(monkeypatch, _speech(1.0))
    client = groq_client.GroqClient()
    monkeypatch.setattr(client, "warm_up", lambda key: None)
    monkeypatch.setattr(
        client,
        "transcribe_audio",
        lambda **kw: groq_client.SttResult(text="make this more polite", model=groq_client.STT_MODEL_ACCURATE, ms=140),
    )
    monkeypatch.setattr(
        client,
        "apply_voice_edit",
        lambda **kw: groq_client.CleanupResult(text="Could you please send the report?", model=groq_client.LLM_MODEL_PRIMARY, ms=110),
    )

    cfg = {**settings.DEFAULTS, "engine_mode": "hybrid", "api_key": "gsk_test_key"}
    ve_flags, out, ended = [], [], threading.Event()
    ctx_fut: Future = Future()
    ctx_fut.set_result(spacing.CaretContext(before_cursor="Hi, ", selected_text="send report asap"))

    d = dictation.Dictation(
        None,
        on_done=lambda *a: (out.append(a), ended.set()),
        on_voice_edit=ve_flags.append,
        get_config=lambda: cfg,
        client=client,
    )
    tag = DictationTag(app="Outlook.exe", context_future=ctx_fut)
    assert d.listen(tag=tag)
    assert mic.played.wait(5)
    d.finish()
    assert ended.wait(5)
    d.close()
    d.executor.shutdown()

    assert ve_flags == [True]
    text, _, _, delivered_tag = out[0]
    assert text == "Could you please send the report?"
    assert delivered_tag.replace_selection is True
    assert delivered_tag.short_source == "Voice Edit"


def test_hybrid_cloud_automatic_offline_fallback_when_cloud_fails(monkeypatch):
    mic = _setup_mic(monkeypatch, _speech(1.2))
    client = groq_client.GroqClient()
    monkeypatch.setattr(client, "warm_up", lambda key: None)

    def fail_stt(**kw):
        raise OSError("getaddrinfo failed")

    monkeypatch.setattr(client, "transcribe_audio", fail_stt)
    monkeypatch.setattr(engine, "any_local_model_installed", lambda: True)
    monkeypatch.setattr(engine, "is_model_installed", lambda d=engine.MODEL_DIR: True)
    monkeypatch.setattr(engine, "is_nemotron_installed", lambda d=None: False)
    monkeypatch.setattr(engine, "load", lambda num_threads: "fake-parakeet")
    monkeypatch.setattr(engine, "transcribe", lambda rec, audio, vocab=None: "Fallback heard twenty five dollars.")

    cfg = {**settings.DEFAULTS, "engine_mode": "hybrid", "api_key": "gsk_test_key"}
    out, ended = [], threading.Event()
    d = dictation.Dictation(
        None,
        on_done=lambda *a: (out.append(("done", a)), ended.set()),
        on_error=lambda *a: (out.append(("error", a)), ended.set()),
        get_config=lambda: cfg,
        client=client,
    )
    tag = DictationTag(app="notepad.exe")
    assert d.listen(tag=tag)
    assert mic.played.wait(5)
    d.finish()
    assert ended.wait(5)
    d.close()
    d.executor.shutdown()

    assert out[0][0] == "done"
    text, _, _, delivered_tag = out[0][1]
    assert text == "Fallback heard $25."
    assert delivered_tag.short_source == "Offline fallback"


def test_hybrid_cloud_saves_retry_cache_when_no_local_model_installed(monkeypatch, tmp_path):
    monkeypatch.setattr(retry_cache, "WAV_FILE", tmp_path / "last_failed.wav")
    monkeypatch.setattr(retry_cache, "META_FILE", tmp_path / "last_failed.json")
    mic = _setup_mic(monkeypatch, _speech(1.2))
    client = groq_client.GroqClient()
    monkeypatch.setattr(client, "warm_up", lambda key: None)
    monkeypatch.setattr(client, "transcribe_audio", lambda **kw: (_ for _ in ()).throw(OSError("getaddrinfo failed")))
    # The fallback checks each model separately, including on developer PCs with both installed.
    monkeypatch.setattr(engine, "is_model_installed", lambda directory=None: False)
    monkeypatch.setattr(engine, "is_nemotron_installed", lambda directory=None: False)

    cfg = {**settings.DEFAULTS, "engine_mode": "hybrid", "api_key": "gsk_test_key"}
    out, retried_signals, ended = [], [], threading.Event()
    d = dictation.Dictation(
        None,
        on_error=lambda msg: (out.append(msg), ended.set()),
        on_retry_changed=lambda: retried_signals.append(True),
        get_config=lambda: cfg,
        client=client,
    )
    assert d.listen(tag=DictationTag(app="chrome.exe"))
    assert mic.played.wait(5)
    d.finish()
    assert ended.wait(5)
    d.close()
    d.executor.shutdown()

    assert "No internet" in out[0]
    assert retried_signals == [True]
    assert retry_cache.pending_audio_ms() is not None


def test_nemotron_streaming_session_end_to_end(monkeypatch):
    mic = _setup_mic(monkeypatch, _speech(1.0))

    class FakeOnlineStream:
        def __init__(self):
            self.opts = {}
            self.samples = 0

        def set_option(self, k, v):
            self.opts[k] = v

        def accept_waveform(self, sr, samples):
            self.samples += len(samples)

        def input_finished(self):
            pass

    class FakeOnlineRec:
        def __init__(self):
            self.last_stream = None

        def create_stream(self):
            self.last_stream = FakeOnlineStream()
            return self.last_stream

        def is_ready(self, st):
            return False

        def decode_stream(self, st):
            pass

        def get_result(self, st):
            return "नमस्ते  दुनिया"

    fake_rec = FakeOnlineRec()
    monkeypatch.setattr(engine, "is_nemotron_installed", lambda d=None: True)
    monkeypatch.setattr(engine, "is_model_installed", lambda d=engine.MODEL_DIR: True)
    threads = []
    monkeypatch.setattr(engine, "load_nemotron", lambda num_threads: threads.append(num_threads) or fake_rec)

    cfg = {**settings.DEFAULTS, "engine_mode": "offline", "offline_model": "auto", "language": "hi"}
    out, ended = [], threading.Event()
    d = dictation.Dictation(
        None,
        on_done=lambda *a: (out.append(a), ended.set()),
        get_config=lambda: cfg,
        reduce_cpu=True,
    )
    tag = DictationTag(app="notepad.exe")
    assert d.listen(tag=tag)
    assert mic.played.wait(5)
    d.finish()
    assert ended.wait(5)
    d.close()
    d.executor.shutdown()

    text, _, _, delivered_tag = out[0]
    assert text == "नमस्ते दुनिया"
    assert fake_rec.last_stream.opts.get("language") == "hi"
    assert threads == [2]
    assert delivered_tag.source_label == "Offline · Nemotron 3.5"


def test_engine_resolve_offline_model(monkeypatch):
    monkeypatch.setattr(engine, "is_model_installed", lambda d=engine.MODEL_DIR: True)
    monkeypatch.setattr(engine, "is_nemotron_installed", lambda d=None: True)
    assert engine.resolve_offline_model("auto", "en") == "parakeet"
    assert engine.resolve_offline_model("auto", "hi") == "nemotron"
    assert engine.resolve_offline_model("auto", "auto") == "nemotron"
    assert engine.resolve_offline_model("nemotron", "en") == "nemotron"
    assert engine.resolve_offline_model("parakeet", "hi") == "parakeet"

    monkeypatch.setattr(engine, "is_nemotron_installed", lambda d=None: False)
    assert engine.resolve_offline_model("auto", "hi") == "parakeet"


def test_pipeline_non_english_skips_english_fillers_and_keeps_dictionary():
    s = {**settings.DEFAULTS, "dictionary": [["मर्मर", "Murmur"]]}
    # German/Hindi words like "er"/"um" aren't stripped in non-English mode.
    assert pipeline.process("Er kommt um acht  मर्मर", s, language="hi") == "Er kommt um acht Murmur"
    # English still strips fillers & converts numbers.
    assert pipeline.process("Um, twenty five dollars.", s, language="en") == "$25."


def test_settings_validates_new_engine_options():
    for key, good, bad in [
        ("engine_mode", "hybrid", "cloud_only"),
        ("engine_mode", "offline", 123),
        ("cleanup_style", "smart", "casual"),
        ("cleanup_style", "polish", ""),
        ("cleanup_style", "exact", None),
        ("cloud_model", "accurate", "large"),
        ("cloud_model", "fast", False),
        ("language", "en", "fr"),
        ("language", "hi", 1),
        ("language", "auto", ""),
        ("offline_model", "auto", "whisper"),
        ("offline_model", "parakeet", None),
        ("offline_model", "nemotron", 0),
    ]:
        assert settings.valid(key, good), (key, good)
        assert not settings.valid(key, bad), (key, bad)


def test_history_stores_optional_source_tag(tmp_path, monkeypatch):
    monkeypatch.setattr(history, "DIR", tmp_path)
    monkeypatch.setattr(history, "FILE", tmp_path / "history.jsonl")
    monkeypatch.setattr(history, "_OLD_FILE", tmp_path / "old.jsonl")
    monkeypatch.setattr(history, "keep", "forever")

    history.add("Cloud dictation.", 2000, "chrome.exe", source="Cloud")
    history.add("Legacy dictation.", 1500, "notepad.exe")
    entries = history.load()
    assert entries[0]["text"] == "Legacy dictation." and "source" not in entries[0]
    assert entries[1]["text"] == "Cloud dictation." and entries[1]["source"] == "Cloud"


def test_pill_voice_edit_state_lifecycle():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    QtWidgets = pytest.importorskip("PySide6.QtWidgets")
    from PySide6.QtCore import Qt
    from murmur import pill

    QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    p = pill.Pill()
    p.setAttribute(Qt.WA_DontShowOnScreen)
    p.ready("hint")
    p.recording()
    assert not p.voice_edit
    p.set_voice_edit(True)
    assert p.voice_edit
    p.done()
    assert not p.voice_edit
    p.timer.stop()
    p.deleteLater()
