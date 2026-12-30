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


@pytest.mark.parametrize("raw", [
    "Sounds good.",
    "Got it, thanks!",
    "See you tomorrow.",
    "Looks good to me.",
    "Are you ready?",
])
def test_needs_llm_cleanup_skips_short_clean_english(raw):
    assert providers._needs_llm_cleanup(raw, config(cleanup_style="smart", language="en")) is False


@pytest.mark.parametrize("raw, overrides", [
    ("Um, sounds good.", {}),
    ("sounds good", {}),
    ("Sounds good", {}),
    ("Meet at five.", {}),
    ("Meet at 5.", {}),
    ("Send it, scratch that.", {}),
    ("New line please.", {}),
    ("The the build failed.", {}),
    ("We should keep all details here.", {}),  # > 5 words
    ("Sounds good.", {"cleanup_style": "polish"}),
    ("Sounds good.", {"language": "hi"}),
    ("Sounds good.", {"language": "auto"}),
])
def test_needs_llm_cleanup_keeps_llm_when_needed(raw, overrides):
    assert providers._needs_llm_cleanup(raw, config(**overrides)) is True


def test_finalize_fast_path_skips_llm_but_keeps_user_rules():
    client = Mock()
    cfg = config(cleanup_style="smart", language="en", dictionary=[["rohid", "Rohit"]])
    result = providers.finalize(
        [providers.Result("Thanks, rohid.", "Cloud · Whisper v3", "Cloud")],
        cfg,
        client,
        groq_client.CancelHandle(),
    )
    assert result.text == "Thanks, Rohit."
    assert result.source == "Cloud"
    client.clean_transcript.assert_not_called()


def test_live_uses_60_90_120_rollover(monkeypatch):
    google = Mock()
    google.cooldown.return_value = 0
    google.stream.return_value = "Long live turn."
    monkeypatch.setattr(gemini, "default_client", google)
    with ThreadPoolExecutor(max_workers=2) as pool:
        session = providers.CloudSession(config(provider="live"), Mock(), pool, groq_client.CancelHandle(), None)
        # 25 s speech + 1 s pause would roll over at 18 s on Groq, but stays a single turn on Live.
        session.add(np.full(25 * SR, .1, np.float32))
        session.add(np.zeros(SR, np.float32))
        result = session.finish()
    assert result.text == "Long live turn."
    assert len(session.segments) == 1
    google.stream.assert_called_once()


def test_live_coalesces_50ms_blocks_to_100ms_and_flushes_tail_before_activity_end(monkeypatch):
    sock = Mock()
    sent = []
    replies = queue.Queue()
    replies.put(json.dumps({"setupComplete": {}}))

    def send(data):
        msg = json.loads(data)
        sent.append(msg)
        if "activityEnd" in msg.get("realtimeInput", {}):
            replies.put(json.dumps({"serverContent": {"inputTranscription": {"text": "coalesced"}}}))
            replies.put(json.dumps({"serverContent": {"generationComplete": True}}))

    sock.send.side_effect = send
    sock.recv.side_effect = lambda: replies.get(timeout=1)
    monkeypatch.setattr(gemini.websocket, "create_connection", lambda *a, **kw: sock)

    frames = queue.Queue()
    # Three 50 ms blocks -> one coalesced 100 ms audio message + one trailing 50 ms flush before activityEnd.
    for _ in range(3):
        frames.put(np.ones(800, np.float32) * 0.1)
    frames.put(None)

    assert gemini.Client().stream("test", {}, frames, groq_client.CancelHandle()) == "coalesced"
    audio_msgs = [m for m in sent if "audio" in m.get("realtimeInput", {})]
    end_idx = next(i for i, m in enumerate(sent) if "activityEnd" in m.get("realtimeInput", {}))
    last_audio_idx = max(i for i, m in enumerate(sent) if "audio" in m.get("realtimeInput", {}))
    assert len(audio_msgs) == 2
    assert last_audio_idx < end_idx


def test_live_cancel_uses_non_blocking_shutdown(monkeypatch):
    sock = Mock()
    gate = queue.Queue()
    recv_calls = [0]

    def recv():
        recv_calls[0] += 1
        if recv_calls[0] == 1:
            return json.dumps({"setupComplete": {}})
        return gate.get(timeout=2)

    def shutdown():
        gate.put(None)

    sock.recv.side_effect = recv
    sock.shutdown.side_effect = shutdown
    monkeypatch.setattr(gemini.websocket, "create_connection", lambda *a, **kw: sock)

    cancel = groq_client.CancelHandle()
    frames = queue.Queue()
    monkeypatch.setattr(sock, "send", lambda data: cancel.cancel() if "activityStart" in data else None)
    with pytest.raises(groq_client.CancelledError):
        gemini.Client().stream("test", {}, frames, cancel)
    sock.shutdown.assert_called_once()
    sock.close.assert_not_called()


def test_gemini_transcribe_uses_compressed_upload_over_5s(monkeypatch):
    client = gemini.Client()
    seen_bodies = []

    def fake_request(key, path, body=None, cancel=None):
        seen_bodies.append(body)
        return {"candidates": [{"finishReason": "STOP", "content": {"parts": [{"text": "ok"}]}}]}

    monkeypatch.setattr(client, "_request", fake_request)
    monkeypatch.setattr(gemini.audio_encode, "_encode_mp3", lambda samples, sr: b"MP3DATA")

    # <= 5 s stays WAV.
    assert client.transcribe("k", np.zeros(4 * SR, np.float32), {}, groq_client.CancelHandle()) == "ok"
    assert seen_bodies[-1]["contents"][0]["parts"][0]["inlineData"]["mimeType"] == "audio/wav"

    # > 5 s uses compressed upload via encode_for_upload.
    assert client.transcribe("k", np.zeros(6 * SR, np.float32), {}, groq_client.CancelHandle()) == "ok"
    assert seen_bodies[-1]["contents"][0]["parts"][0]["inlineData"]["mimeType"] == "audio/mpeg"


def test_gemini_pool_reuses_keepalive_and_retries_stale_socket(monkeypatch):
    client = gemini.Client()
    created = []

    class FakeResp:
        def __init__(self, payload, status=200):
            self.status = status
            self._payload = payload
            self.will_close = False

        def read(self):
            return self._payload

        def getheader(self, name, default=""):
            return "keep-alive" if name.lower() == "connection" else default

    class FakeConn:
        def __init__(self, host, timeout=10, context=None):
            self.timeout = timeout
            self.sock = Mock()
            self.connected = 0
            self.closed = False
            self.fail_next = False
            created.append(self)

        def connect(self):
            self.connected += 1

        def request(self, method, path, body, headers):
            if self.fail_next:
                self.fail_next = False
                raise ConnectionResetError("stale")

        def getresponse(self):
            return FakeResp(b'{"ok": true}')

        def close(self):
            self.closed = True
            self.sock = None

    monkeypatch.setattr(gemini.http.client, "HTTPSConnection", FakeConn)
    assert client._request("k", "p", {"a": 1}) == {"ok": True}
    assert len(created) == 1 and created[0].connected == 1 and len(client._pool) == 1
    # Second request reuses pooled keep-alive socket (no new connect).
    assert client._request("k", "p", {"a": 2}) == {"ok": True}
    assert len(created) == 1 and created[0].connected == 1
    # Stale socket failure retries once on a fresh connection.
    created[0].fail_next = True
    assert client._request("k", "p", {"a": 3}) == {"ok": True}
    assert len(created) == 2 and created[0].closed and created[1].connected == 1


def test_matches_reuses_parallel_finish_snapshot_without_extra_uia_read(monkeypatch):
    reader = spacing.CaretReader.__new__(spacing.CaretReader)
    target = ((123, 456), 1)
    orig = Future()
    orig.set_result(spacing.CaretContext(field=(1, 2, 3)))
    snap = Future()
    snap.set_result(spacing.CaretSnapshot(before="a.", field=(1, 2, 3), blocked=False, target=target))
    tag = SimpleNamespace(target=target, context_future=orig, replace_selection=False, selected_text=None,
                          caret=(snap, 100.0))
    monkeypatch.setattr(inserter, "destination", lambda: target)
    reader.start_context = Mock(side_effect=AssertionError("should reuse finish snapshot"))
    assert reader.matches(tag, typed_at=50.0) is True
    # Mismatched field in finish snapshot fails safely.
    bad_snap = Future()
    bad_snap.set_result(spacing.CaretSnapshot(before="a.", field=(9, 9, 9), blocked=False, target=target))
    tag.caret = (bad_snap, 100.0)
    assert reader.matches(tag, typed_at=50.0) is False


def test_groq_speculative_cleanup_pipelines_non_final_segments():
    client = Mock()
    client.transcribe_audio.side_effect = [
        groq_client.SttResult("um first long segment here", groq_client.STT_MODEL_ACCURATE, 50),
        groq_client.SttResult("um second final segment here", groq_client.STT_MODEL_ACCURATE, 50),
    ]
    cleaned_inputs = []

    def fake_clean(**kw):
        cleaned_inputs.append(kw["raw"])
        return groq_client.CleanupResult(kw["raw"].replace("um ", "").capitalize() + ".", groq_client.LLM_MODEL_PRIMARY, 30)

    client.clean_transcript.side_effect = fake_clean
    cfg = config(provider="groq", cleanup_style="smart", language="en")
    with ThreadPoolExecutor(max_workers=4) as pool:
        session = providers.CloudSession(cfg, client, pool, groq_client.CancelHandle(), None, app="Notepad")
        session.add(np.full(19 * SR, 0.2, np.float32))
        session.add(np.zeros(SR, np.float32))  # triggers non-final rollover flush on segment 0
        assert len(session.segments) == 1
        # Wait for segment 0's STT + speculative cleanup to complete while "still recording".
        session.segments[0].future.result(timeout=5)
        assert session.segments[0].clean_future is not None
        session.segments[0].clean_future.result(timeout=5)
        assert cleaned_inputs == ["um first long segment here"]
        # Now finish segment 1; segment 0's precleaned result must be reused (only 2 total LLM calls).
        session.add(np.full(2 * SR, 0.2, np.float32))
        res = session.finish(app="Notepad")
    assert res.text == "First long segment here. Second final segment here."
    assert client.clean_transcript.call_count == 2
