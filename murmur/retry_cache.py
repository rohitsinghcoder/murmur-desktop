"""Atomic, per-recording Windows DPAPI recovery. Only failed ranges need another upload."""
import base64
import json
import logging
import os
import threading
import time
from dataclasses import asdict

from . import audio_encode, groq_client, history, providers, secrets
from .audio import SR

log = logging.getLogger(__name__)
WAV_FILE = history.DIR / "last_failed.wav"
META_FILE = history.DIR / "last_failed.json"
_lock = threading.RLock()


def _entries():
    return sorted(META_FILE.parent.glob(META_FILE.stem + "-*.dpapi"))


def _store(payload):
    if not secrets._dpapi_available():
        return None
    try:
        with _lock:
            path = META_FILE.with_name(f"{META_FILE.stem}-{time.time_ns()}.dpapi")
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            with tmp.open("w", encoding="ascii") as f:
                f.write(secrets.protect(json.dumps(payload)))
                f.flush()
                os.fsync(f.fileno())
            tmp.replace(path)
            return payload["audioMs"]
    except (OSError, ValueError):
        log.warning("Could not encrypt failed recording")
        return None


def _migrate():
    if not WAV_FILE.exists() or not META_FILE.exists():
        return
    data = json.loads(META_FILE.read_text(encoding="utf8"))
    clip = base64.b64encode(WAV_FILE.read_bytes()).decode("ascii")
    if _store(dict(audioMs=data["audioMs"], app=data.get("app"), parts=[{"wav": clip}])):
        WAV_FILE.unlink(missing_ok=True)
        META_FILE.unlink(missing_ok=True)


_stamp = None
_duration = None


def pending_audio_ms():
    global _stamp, _duration
    with _lock:
        try:
            _migrate()
            paths = _entries()
            if not paths:
                return None
            if paths[0] != _stamp:
                _duration = int(_read(paths[0])["audioMs"])
                _stamp = paths[0]
            return _duration
        except (ValueError, KeyError, OSError, TypeError):
            return None


def _read(path):
    return json.loads(secrets.unprotect(path.read_text(encoding="ascii")) or "{}")


def dismiss(path=None):
    with _lock:
        if path is None:
            paths = _entries()
            if not paths:
                return
            path = paths[0]
        path.unlink(missing_ok=True)


def _encode(samples):
    return base64.b64encode(audio_encode.encode_wav(samples, SR)).decode("ascii")


def save(samples, audio_ms, app=None, before_cursor=None):
    prepared = audio_encode.trim_and_normalize(samples, SR)
    if audio_ms < 500 or prepared.samples.size < SR // 2:
        return None
    return _store(dict(audioMs=audio_ms, app=app, parts=[{"wav": _encode(prepared.samples)}]))


def save_segments(segments, audio_ms, app, cfg):
    if cfg.get("private_mode") or cfg.get("keep_history") == "off" or not segments:
        return None
    parts = [{"result": asdict(s.result)} if s.result and s.result.text else {"wav": _encode(s.audio)}
             for s in segments]
    options = {k: cfg[k] for k in ("cleanup_style", "language", "digits", "remove_fillers", "voice_commands")
               if k in cfg}
    return _store(dict(audioMs=audio_ms, app=app, parts=parts, options=options))


def retry(cfg, api_key, client=groq_client.default_client, transcribe_offline=None, deliver=None):
    if cfg.get("private_mode"):
        raise RuntimeError("Turn off private mode to recover a recording")
    with _lock:
        _migrate()
        paths = _entries()
        if not paths:
            raise RuntimeError("No failed recording found")
        path = paths[0]
        payload = _read(path)
    cfg = {**cfg, **payload.get("options", {}), "api_key": api_key}
    provider = providers.route(cfg)
    cancel = groq_client.CancelHandle()
    parts = []
    for part in payload["parts"]:
        if "result" in part:
            result = providers.Result(**part["result"])
        else:
            audio = audio_encode.wav_bytes_to_floats(base64.b64decode(part["wav"]))
            if provider == "offline":
                if not transcribe_offline:
                    raise RuntimeError("No compatible offline model")
                raw = transcribe_offline(audio, cfg.get("language", "en"))
                result = providers.Result(raw, "Offline", "Offline")
            else:
                result = providers.recognize(audio, cfg, provider, cancel, client)
            if not result.text.strip():
                raise RuntimeError("No speech found in saved recording")
        parts.append(result)
    app = payload.get("app")
    result = providers.finalize(parts, cfg, client, cancel, app)
    if not result.text.strip():
        raise RuntimeError("No speech found in saved recording")
    if deliver and not deliver(result.text):
        raise RuntimeError("Clipboard unavailable")
    dismiss(path)
    return result.text, payload["audioMs"], app, result.source
