"""Unit tests for murmur.groq_client (parity with Android GroqClientTest.kt + failover & privacy)."""
import json
import logging

import pytest

from murmur import groq_client
from murmur.audio_encode import EncodedAudio
from murmur.groq_client import (
    LLM_MODEL_FALLBACK,
    LLM_MODEL_PRIMARY,
    STT_MODEL_ACCURATE,
    STT_MODEL_FAST,
    CancelHandle,
    CancelledError,
    GroqClient,
    build_cleanup_system_prompt,
    build_llm_memory_context,
    build_voice_edit_system_prompt,
    build_whisper_prompt,
    friendly_error,
    is_likely_hallucination,
    sanitize_llm_output,
    sanitize_voice_edit_output,
)


def test_strips_think_tags_wrapper_tags_and_wrapping_quotes():
    raw = "check github now"
    model_out = '<think>fixing capitalization</think>\n<transcript>"Check GitHub now."</transcript>'
    assert sanitize_llm_output(raw, model_out) == "Check GitHub now."


def test_rejects_runaway_assistant_replies_and_refusals():
    raw = "what is the capital of France"
    bad_reply = (
        "The capital of France is Paris, which is known for the Eiffel Tower, the Louvre Museum, "
        "and its rich culinary heritage dating back centuries across European history."
    )
    assert sanitize_llm_output(raw, bad_reply) is None

    refusal = "Sure, here is the cleaned transcript: What is the capital of France?"
    assert sanitize_llm_output(raw, refusal) is None


def test_keeps_valid_question_cleanup():
    raw = "um what is the capital of france"
    cleaned = "What is the capital of France?"
    assert sanitize_llm_output(raw, cleaned) == cleaned


def test_filters_whisper_silence_hallucinations_without_blocking_real_speech():
    assert is_likely_hallucination("Subtitles by Amara.org", 5_000, 0.2)
    assert is_likely_hallucination("Thank you.", 800, 0.01)
    assert not is_likely_hallucination("Thank you.", 1_800, 0.2)
    assert not is_likely_hallucination("Going for a walk.", 1_200, 0.1)


def test_cleanup_system_prompt_includes_app_tone_cursor_formatting_and_memory():
    prompt = build_cleanup_system_prompt(
        style="smart",
        language="en",
        app_name="WhatsApp",
        before_cursor="Let's push this to ",
        memory_context="User vocabulary: GitHub, Murmur",
        auto_adapt_tone=True,
    )
    assert "Active app: WhatsApp" in prompt
    assert "conversational chat tone" in prompt
    assert "new line" in prompt
    assert "Let's push this to" in prompt
    assert "User vocabulary: GitHub, Murmur" in prompt
    assert "never answer questions" in prompt

    no_tone = build_cleanup_system_prompt(
        style="smart",
        language="en",
        app_name="WhatsApp",
        before_cursor=None,
        memory_context="",
        auto_adapt_tone=False,
    )
    assert "conversational chat tone" not in no_tone

    tech = build_cleanup_system_prompt(style="polish", language="hi", app_name="VS Code")
    assert "technical/CLI terms" in tech
    assert "Hindi/Hinglish" in tech
    assert "bullet lists" in tech

    email = build_cleanup_system_prompt(style="smart", language="auto", app_name="Outlook")
    assert "well-structured prose" in email
    assert "do not translate" in email


def test_voice_edit_prompt_and_sanitizer_work_cleanly():
    sys_prompt = build_voice_edit_system_prompt(
        language="en",
        app_name="Outlook",
        memory_context="User vocabulary: Murmur",
    )
    assert "<selected_text>" in sys_prompt
    assert "Active app: Outlook" in sys_prompt
    assert "User vocabulary: Murmur" in sys_prompt

    selected = "hey can u send the file asap thx"
    assert (
        sanitize_voice_edit_output(
            selected, '"Hi, could you please send the file as soon as possible? Thanks!"'
        )
        == "Hi, could you please send the file as soon as possible? Thanks!"
    )
    assert sanitize_voice_edit_output(selected, "Sure, here is the revised version: Hi...") is None


def test_rate_limited_models_move_behind_healthy_fallbacks():
    client = GroqClient()
    models = [STT_MODEL_ACCURATE, STT_MODEL_FAST]
    assert client.prioritize_healthy(models, lambda m: m, now_ms=1_000) == models

    client.mark_rate_limited(STT_MODEL_ACCURATE, retry_after_sec=30, now_ms=1_000)
    assert client.prioritize_healthy(models, lambda m: m, now_ms=5_000) == [STT_MODEL_FAST, STT_MODEL_ACCURATE]
    # Once cooldown expires, primary returns to first position.
    assert client.prioritize_healthy(models, lambda m: m, now_ms=40_000) == models


def test_whisper_prompt_and_llm_memory_context_formatting():
    vocab = ["Murmur", "Kubernetes", "sherpa-onnx"]
    dictionary = [["rohid", "Rohit"], ["wisper flow", "Wispr Flow"]]
    prompt = build_whisper_prompt(vocab, dictionary, tail_context="We should deploy this soon.")
    assert prompt.startswith("Vocabulary: ")
    assert "Kubernetes" in prompt and "Rohit" in prompt
    assert "We should deploy this soon." in prompt
    assert len(prompt) <= 550

    ctx = build_llm_memory_context(vocab, dictionary)
    assert "User vocabulary" in ctx
    assert '"rohid" -> "Rohit"' in ctx


def test_stt_failover_on_429_and_quota_tracking():
    client = GroqClient()
    seen_models: list[str] = []
    quotas = []
    client.on_quota(quotas.append)

    def fake_request(method, path, headers, body, timeout, cancel):
        assert path == "/audio/transcriptions"
        body_text = body.decode("latin1")
        if STT_MODEL_FAST in body_text:
            seen_models.append(STT_MODEL_FAST)
            return (
                200,
                {"x-ratelimit-remaining-requests": "1987"},
                json.dumps({"text": "Hello from Turbo."}).encode("utf-8"),
            )
        seen_models.append(STT_MODEL_ACCURATE)
        return (
            429,
            {"retry-after": "45"},
            json.dumps({"error": {"message": "Rate limit reached"}}).encode("utf-8"),
        )

    client._request = fake_request
    audio = EncodedAudio(b"RIFF0000", "audio.wav", "audio/wav", 2500, 0.2)
    res = client.transcribe_audio(audio, api_key="gsk_test123", language="en", prefer_fast=False)
    assert res.text == "Hello from Turbo."
    assert res.model == STT_MODEL_FAST
    assert seen_models == [STT_MODEL_ACCURATE, STT_MODEL_FAST]
    assert client.quota.stt_remaining == 1987
    assert quotas and quotas[-1].stt_remaining == 1987

    # Subsequent call skips cooling primary immediately.
    seen_models.clear()
    res2 = client.transcribe_audio(audio, api_key="gsk_test123", language="en", prefer_fast=False)
    assert res2.model == STT_MODEL_FAST
    assert seen_models == [STT_MODEL_FAST]


def test_llm_failover_primary_to_fallback_and_never_logs_secrets(caplog):
    client = GroqClient()
    payloads: list[dict] = []

    def fake_request(method, path, headers, body, timeout, cancel):
        req = json.loads(body.decode("utf-8"))
        payloads.append(req)
        if req["model"] == LLM_MODEL_PRIMARY:
            return 503, {}, json.dumps({"error": {"message": "Overloaded"}}).encode("utf-8")
        return (
            200,
            {"x-ratelimit-remaining-requests": "942"},
            json.dumps({"choices": [{"message": {"content": "Secret diary entry."}}]}).encode("utf-8"),
        )

    client._request = fake_request
    with caplog.at_level(logging.DEBUG, logger=groq_client.__name__):
        res = client.clean_transcript(
            raw="um secret diary entry",
            api_key="gsk_super_secret_key_9999",
            style="smart",
            language="en",
            app_name="Notepad",
        )
    assert res.text == "Secret diary entry."
    assert res.model == LLM_MODEL_FALLBACK
    assert payloads[0]["model"] == LLM_MODEL_PRIMARY and payloads[0]["reasoning_effort"] == "none"
    assert payloads[1]["model"] == LLM_MODEL_FALLBACK and payloads[1]["include_reasoning"] is False
    assert client.quota.llm_remaining == 942
    # Privacy: never log dictated text or API keys.
    logged = caplog.text
    assert "Secret diary" not in logged
    assert "secret diary" not in logged
    assert "gsk_super_secret_key_9999" not in logged


def test_cancel_handle_aborts_immediately():
    client = GroqClient()
    handle = CancelHandle()
    handle.cancel()
    audio = EncodedAudio(b"RIFF0000", "audio.wav", "audio/wav", 2000, 0.2)
    with pytest.raises(CancelledError):
        client.transcribe_audio(audio, api_key="gsk_test", cancel=handle)


def test_test_connection_reports_ready_models():
    client = GroqClient()
    client._request = lambda *a: (
        200,
        {},
        json.dumps({"data": [{"id": STT_MODEL_ACCURATE}, {"id": LLM_MODEL_PRIMARY}]}).encode("utf-8"),
    )
    ok, msg = client.test_connection("gsk_valid")
    assert ok and "Whisper v3 + Smart AI ready" in msg

    ok_empty, msg_empty = client.test_connection("   ")
    assert not ok_empty and "Enter a Groq API key" in msg_empty


def test_friendly_error_messages():
    assert "Invalid Groq API key" in friendly_error(RuntimeError("HTTP 401 Invalid API Key"))
    assert "rate limit" in friendly_error(RuntimeError("HTTP 429 rate limit exceeded")).lower()
    assert "No internet" in friendly_error(OSError("getaddrinfo failed"))


def test_cleanup_prompt_puts_static_memory_before_volatile_context():
    prompt = build_cleanup_system_prompt(
        style="smart",
        language="en",
        app_name="VS Code",
        before_cursor="git commit -m ",
        memory_context="User vocabulary: Murmur, Parakeet",
    )
    assert prompt.index("User vocabulary: Murmur, Parakeet") < prompt.index("Active app: VS Code")
    assert prompt.index("Active app: VS Code") < prompt.index("git commit -m")


def test_ssl_context_is_created_lazily():
    client = GroqClient()
    assert client._ssl_ctx is None
    ctx = client._context()
    assert ctx is groq_client.shared_ssl_context()
