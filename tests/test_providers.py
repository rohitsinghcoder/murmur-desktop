"""No live credentials, microphone or user recordings."""
import json
import queue
from concurrent.futures import Future, ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from murmur import engine, gemini, groq_client, inserter, pipeline, providers, retry_cache, secrets, settings, spacing
from murmur.audio import SR


def config(**kwargs):
    return {**settings.DEFAULTS, "api_key": "test", "gemini_key": "test", **kwargs}


@pytest.mark.parametrize("provider,lang,style,want", [
    ("auto", "en", "smart", "gemini"), ("auto", "en", "polish", "groq"),
    ("auto", "hi", "smart", "gemini"), ("auto", "hinglish", "smart", "gemini"),
    ("live", "en", "exact", "live"), ("groq", "en", "smart", "groq"),
])
def test_routes(provider, lang, style, want):
    cfg = config(provider=provider, language=lang, cleanup_style=style)
    assert providers.route(cfg) == want
    assert providers.route(dict(cfg, private_mode=True)) == "offline"
    assert providers.route(dict(cfg, engine_mode="offline")) == "offline"


def test_missing_pinned_key_never_routes_to_other_cloud():
    assert providers.route(config(provider="groq", api_key="")) == "offline"
    assert providers.route(config(provider="live", gemini_key="")) == "offline"


def test_auto_rate_limit(monkeypatch):
    client = gemini.Client()
    monkeypatch.setattr(gemini, "default_client", client)
    client.limited(gemini.MODEL, 30)
    assert providers.route(config(provider="auto")) == "groq"
    assert providers.route(config(provider="auto", api_key="")) == "offline"
    assert providers.route(config(provider="live")) == "live"


def test_gemini_storage(tmp_path, monkeypatch):
    monkeypatch.setattr(secrets, "FILE", tmp_path / "keys.json")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    secrets.set_groq_api_key("old-secret")
    secrets.set_gemini_api_key("new-secret")
    assert "new-secret" not in secrets.FILE.read_text()
    assert secrets.get_gemini_api_key() == "new-secret"
    secrets.set_gemini_api_key("")
    assert not secrets.get_gemini_api_key()
    assert secrets.get_groq_api_key() == "old-secret"


def test_config_exact_and_smart():
    assert gemini.config("hi", True, ["Rohit"], "draft") == {
        "languageCodes": ["hi-IN"], "mode": "SMART", "sourceText": "draft", "customVocabulary": ["Rohit"]}
    assert gemini.config("auto", False, selection="not sent") == {"mode": "VERBATIM"}
    assert gemini.config("hinglish", True) == {"mode": "SMART"}
    cfg = config(vocabulary=["First", "Second", "Third"], learned_words=["Second"])
    assert providers.terms_for(cfg)[:2] == ["Second", "Third"]


def test_private_and_history_off_never_save(monkeypatch):
    store = Mock()
    monkeypatch.setattr(retry_cache, "_store", store)
    for cfg in (config(private_mode=True), config(keep_history="off")):
        assert retry_cache.save_segments([object()], 9000, None, cfg) is None
    store.assert_not_called()


def test_encrypted_queue_only_retries_failed_ranges(tmp_path, monkeypatch):
    monkeypatch.setattr(retry_cache, "META_FILE", tmp_path / "last_failed.json")
    monkeypatch.setattr(retry_cache, "WAV_FILE", tmp_path / "last_failed.wav")
    first = providers.Result("start", "Cloud", "Cloud")
    samples = np.full(SR, 0.2, np.float32)
    parts = [providers.Segment(samples, None, first), providers.Segment(samples, None)]
    cfg = config(cleanup_style="exact")
    retry_cache.save_segments(parts, 2000, "example.exe", cfg)
    retry_cache.save(samples, 1000, "second.exe")
    assert len(list(tmp_path.iterdir())) == 2
    for f in tmp_path.iterdir():
        assert f.read_bytes().startswith(b"dpapi:")
        assert all(t not in f.read_bytes() for t in (b"example.exe", b"RIFF", b"start", b"second.exe"))
    client = Mock()
    client.transcribe_audio.return_value = groq_client.SttResult("finish", "test", 10)
    with pytest.raises(RuntimeError, match="Clipboard"):
        retry_cache.retry(cfg, "test", client, deliver=lambda text: False)
    assert retry_cache.pending_audio_ms() == 2000
    result = retry_cache.retry(cfg, "test", client)
    assert result[0] == "start finish"
    assert client.transcribe_audio.call_count == 2
    assert retry_cache.pending_audio_ms() == 1000


def test_six_minutes_preserved_and_only_missing_segment_decoded():
    client = Mock()
    failed = []
    def recognize(**kwargs):
        ms = kwargs["audio"].duration_ms
        if not failed:
            failed.append(ms)
            raise OSError("offline")
        return groq_client.SttResult("success", "test", 20)

    client.transcribe_audio.side_effect = recognize
    local = Mock(return_value=("recovered", "test"))
    with ThreadPoolExecutor(max_workers=1) as pool:
        session = providers.CloudSession(config(cleanup_style="exact"), client, pool, groq_client.CancelHandle(), local)
        frame = np.full(SR, 0.1, np.float32)
        for _ in range(360):
            session.add(frame)
        result = session.finish()
    assert sum(len(s.audio) for s in session.segments) == 360 * SR
    assert len(session.segments) > 1 and local.call_count == 1
    assert result.text.split() == ["recovered"] + ["success"] * (len(session.segments)-1)


def test_truncated_cleanup_never_replaces_raw():
    client = groq_client.GroqClient()
    client._request = Mock(return_value=(200, {}, json.dumps({
        "choices": [{"message": {"content": "We should"}, "finish_reason": "length"}]}).encode()))
    raw = "We should keep all details here."
    result = providers.finalize([providers.Result(raw, "Whisper", "Cloud")], config(), client,
                                groq_client.CancelHandle())
    assert result.text == raw and "Local cleanup" in result.label
    assert groq_client.sanitize_llm_output(raw * 100, "We should") is None


def test_incomplete_gemini_response():
    client = gemini.Client()
    client._request = Mock(return_value={"candidates": [{"finishReason": "MAX_TOKENS"}]})
    with pytest.raises(ValueError, match="Incomplete"):
        client.transcribe("test", np.zeros(800, np.float32), {}, groq_client.CancelHandle())


def test_cancel_all_active_requests():
    handle = groq_client.CancelHandle()
    a, b, c = Mock(), Mock(), Mock()
    for obj in (a, b, c):
        handle.attach(obj)
    handle.detach(c)
    handle.cancel()
    a.close.assert_called_once()
    b.close.assert_called_once()
    c.close.assert_not_called()


def test_live_ignores_interim_until_complete(monkeypatch):
    sock = Mock()
    replies = queue.Queue()
    replies.put(json.dumps({"setupComplete": {}}))
    def send(data):
        if "activityEnd" in data:
            for event in ({"interimInputTranscription": {"text": "wrong"}},
                          {"inputTranscription": {"text": "final"}}, {"generationComplete": True}):
                replies.put(json.dumps({"serverContent": event}))
    sock.send.side_effect = send
    sock.recv.side_effect = lambda: replies.get(timeout=1)
    monkeypatch.setattr(gemini.websocket, "create_connection", lambda *a, **kw: sock)
    frames = queue.Queue()
    frames.put(np.ones(800, np.float32))
    frames.put(None)
    assert gemini.Client().stream("test", {}, frames, groq_client.CancelHandle()) == "final"
    sock.shutdown.assert_called_once()


def test_destination_and_changed_selection(monkeypatch):
    reader = spacing.CaretReader.__new__(spacing.CaretReader)
    orig = Future()
    orig.set_result(spacing.CaretContext(selected_text="first"))
    tag = SimpleNamespace(target=((123, 456), 1), context_future=orig, replace_selection=True, selected_text="first")
    monkeypatch.setattr(inserter, "destination", lambda: ((999, 456), 1))
    assert not reader.matches(tag)
    assert inserter.paste("stop", target=tag.target) == "held"
    monkeypatch.setattr(inserter, "destination", lambda: tag.target)
    current = Future()
    current.set_result(spacing.CaretContext(selected_text="second"))
    reader.start_context = lambda *args: current
    assert not reader.matches(tag)
    reader.start_context = lambda *args: orig
    assert reader.matches(tag)


def test_exact_means_literal():
    text = "Um, twenty two new line my email."
    cfg = config(cleanup_style="exact", snippets=[["my email", "address"]])
    assert pipeline.process(text, cfg) == text


def test_indian_formatting_and_script():
    assert pipeline.process("कल 3:30 पे PR रिव्यू करते हैं।", config(), "hinglish") == "Kal 3:30 pe PR review karte hain."
    assert pipeline.process("two lakh fifty thousand rupees", config()) == "₹2,50,000"
    assert pipeline.process("one crore twenty five lakh rupees", config()) == "₹1,25,00,000"
    assert pipeline.process("fourteenth of February twenty twenty six", config()) == "14 February 2026"


def test_empty_local_segment_retried_with_context(monkeypatch):
    decode = Mock(side_effect=[[], [(" sample", .4)]])
    monkeypatch.setattr(engine, "_decode", decode)
    assert engine.tokens(None, np.full(SR, .1, np.float32)) == [(" sample", .2)]
    assert len(decode.call_args.args[1]) == int(SR * 1.2)

def test_gemini_primary_single_request_keeps_other_services_idle(monkeypatch):
    google = Mock()
    google.transcribe.return_value = "Hello, Murmur."
    monkeypatch.setattr(gemini, "default_client", google)
    cfg = config(provider="gemini")
    local, groq = Mock(), Mock()
    with ThreadPoolExecutor(max_workers=2) as pool:
        session = providers.CloudSession(cfg, groq, pool, groq_client.CancelHandle(), local)
        for _ in range(2):
            session.add(np.full(20 * SR, .1, np.float32))
            session.add(np.zeros(SR, np.float32))
        result = session.finish()
    assert result.source == "Gemini"
    google.transcribe.assert_called_once()
    assert google.transcribe.call_args.args[2]["mode"] == "SMART"
    assert not groq.mock_calls and not local.mock_calls


def test_live_defers_joining_the_clip_until_recovery(monkeypatch):
    google = Mock()
    google.cooldown.return_value = 0
    google.stream.return_value = "Hello."
    monkeypatch.setattr(gemini, "default_client", google)
    with ThreadPoolExecutor(max_workers=2) as pool:
        session = providers.CloudSession(config(provider="live"), Mock(), pool, groq_client.CancelHandle(), None)
        session.add(np.full(SR, .1, np.float32))
        session.add(np.full(SR, .2, np.float32))
        join = Mock(wraps=np.concatenate)
        monkeypatch.setattr(np, "concatenate", join)
        assert session.finish().text == "Hello."
        join.assert_not_called()
        clip = session.segments[0].audio
        assert len(clip) == 2 * SR and clip is session.segments[0].audio
        join.assert_called_once()


def test_gemini_live_interruption_falls_back_to_same_service(monkeypatch):
    google = Mock()
    google.cooldown.return_value = 0
    google.stream.side_effect = OSError("High demand")
    google.transcribe.return_value = "Recovered."
    monkeypatch.setattr(gemini, "default_client", google)
    groq, local = Mock(), Mock()
    with ThreadPoolExecutor(max_workers=2) as pool:
        session = providers.CloudSession(config(provider="live"), groq, pool, groq_client.CancelHandle(), local)
        session.add(np.full(SR, .1, np.float32))
        result = session.finish()
    assert result.text == "Recovered."
    google.stream.assert_called_once()
    google.transcribe.assert_called_once()
    assert not groq.mock_calls and not local.mock_calls


def test_gemini_pinned_uses_local_when_limited(monkeypatch):
    google = gemini.Client()
    google.limited(gemini.MODEL, 60)
    monkeypatch.setattr(gemini, "default_client", google)
    groq = Mock()
    with ThreadPoolExecutor(max_workers=2) as pool:
        session = providers.CloudSession(config(provider="gemini"), groq, pool, groq_client.CancelHandle(),
                                         lambda audio, cfg: ("Local result", "test"))
        session.add(np.full(SR, .1, np.float32))
        result = session.finish()
    assert result.text == "Local result"
    assert google.requests == 0 and not groq.mock_calls
