"""Unit tests for Windows DPAPI encrypted secret storage and failed-recording retry cache."""
import json
import sys

import numpy as np
import pytest

from murmur import groq_client, retry_cache, secrets, settings
from murmur.audio import SR


def _tone(secs: float, amp: float = 0.2) -> np.ndarray:
    t = np.arange(int(secs * SR), dtype=np.float32) / SR
    return (amp * np.sin(2 * np.pi * 260.0 * t)).astype(np.float32)


def test_keys_share_one_read_and_pick_up_changes(monkeypatch):
    calls = []

    def read():
        calls.append(1)
        return {"groq_api_key_enc": secrets.protect(str(len(calls))), "gemini_api_key_enc": secrets.protect("test")}

    monkeypatch.setattr(secrets, "_read_store", read)
    assert secrets.get_api_keys() == ("1", "test")
    assert secrets.get_api_keys() == ("2", "test")
    assert len(calls) == 2


def test_dpapi_protect_and_unprotect_roundtrip():
    secret = "gsk_test_0123456789abcdef"
    enc = secrets.protect(secret)
    if sys.platform == "win32":
        assert enc.startswith("dpapi:")
    assert secret not in enc
    assert secrets.unprotect(enc) == secret
    assert secrets.unprotect("dpapi:not-valid-cipher!!!") is None


def test_secrets_store_migrates_legacy_plaintext_and_env_fallback(tmp_path, monkeypatch):
    store = tmp_path / "secrets.json"
    monkeypatch.setattr(secrets, "FILE", store)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)

    assert not secrets.has_groq_api_key()
    assert secrets.mask_api_key("") == "Not set"
    assert secrets.mask_api_key("short") == "••••"
    assert secrets.mask_api_key("gsk_abcdef1234567890") == "gsk_ab••••7890"

    # Environment variable fallback when file doesn't have a key.
    monkeypatch.setenv("GROQ_API_KEY", "gsk_env_fallback_9999")
    assert secrets.get_groq_api_key() == "gsk_env_fallback_9999"

    # Legacy plaintext migration on read.
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    store.write_text(json.dumps({"groq_api_key": "gsk_legacy_plain_1234"}), encoding="utf-8")
    assert secrets.get_groq_api_key() == "gsk_legacy_plain_1234"
    migrated = json.loads(store.read_text(encoding="utf-8"))
    assert "groq_api_key" not in migrated
    assert "groq_api_key_enc" in migrated
    assert "gsk_legacy_plain_1234" not in store.read_text(encoding="utf-8")

    # Clearing removes the stored key.
    secrets.set_groq_api_key("")
    assert secrets.get_groq_api_key() == ""


def test_retry_cache_save_retry_cloud_and_dismiss(tmp_path, monkeypatch):
    monkeypatch.setattr(retry_cache, "WAV_FILE", tmp_path / "last_failed.wav")
    monkeypatch.setattr(retry_cache, "META_FILE", tmp_path / "last_failed.json")

    assert retry_cache.pending_audio_ms() is None
    # Too short or silent clips are ignored.
    assert retry_cache.save(_tone(0.2), 200, "chrome.exe") is None
    assert retry_cache.save(np.zeros(SR, np.float32), 1000, "chrome.exe") is None

    saved = retry_cache.save(_tone(1.5), 1500, "Code.exe", "git commit -m ")
    assert saved == 1500
    assert retry_cache.pending_audio_ms() == 1500

    client = groq_client.GroqClient()
    monkeypatch.setattr(
        client,
        "transcribe_audio",
        lambda **kw: groq_client.SttResult(text="um fix the bug", model=groq_client.STT_MODEL_ACCURATE, ms=120),
    )
    monkeypatch.setattr(
        client,
        "clean_transcript",
        lambda **kw: groq_client.CleanupResult(text="Fix the bug.", model=groq_client.LLM_MODEL_PRIMARY, ms=90),
    )

    text, audio_ms, app_name, source = retry_cache.retry(
        settings.DEFAULTS, api_key="gsk_valid", client=client
    )
    assert text == "Fix the bug."
    assert audio_ms == 1500
    assert app_name == "Code.exe"
    assert source == "Cloud"
    # Cache is dismissed after successful retry.
    assert retry_cache.pending_audio_ms() is None


def test_retry_cache_offline_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr(retry_cache, "WAV_FILE", tmp_path / "last_failed.wav")
    monkeypatch.setattr(retry_cache, "META_FILE", tmp_path / "last_failed.json")

    assert retry_cache.save(_tone(1.2), 1200, "notepad.exe") == 1200
    cfg = {**settings.DEFAULTS, "engine_mode": "offline"}
    text, audio_ms, app_name, source = retry_cache.retry(
        cfg,
        api_key="",
        transcribe_offline=lambda samples, lang: "um twenty five dollars",
    )
    assert text == "$25"
    assert audio_ms == 1200 and app_name == "notepad.exe" and source == "Offline"
    assert retry_cache.pending_audio_ms() is None

    # Failing when neither cloud nor offline is available keeps the file intact.
    assert retry_cache.save(_tone(1.2), 1200, "notepad.exe") == 1200
    with pytest.raises(RuntimeError):
        retry_cache.retry(cfg, api_key="", transcribe_offline=None)
    assert retry_cache.pending_audio_ms() == 1200
    retry_cache.dismiss()
    assert retry_cache.pending_audio_ms() is None
