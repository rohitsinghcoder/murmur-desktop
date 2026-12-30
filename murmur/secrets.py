"""Encrypted secret storage (Groq and Gemini API keys) in %USERPROFILE%\\.murmur\\secrets.json.

Uses Windows DPAPI (CryptProtectData / CryptUnprotectData) bound to the current Windows user,
mirroring the Android app's Keystore AES-256-GCM SecurePrefs. Keys are kept out of settings.json
and are never logged.
"""
import base64
import ctypes
import json
import logging
import os
import sys
import threading
from ctypes import wintypes

from .history import DIR

FILE = DIR / "secrets.json"
_PREFIX = "dpapi:"
_ENTROPY = b"MurmurDesktop-Secrets-v1"
_CRYPTPROTECT_UI_FORBIDDEN = 0x01
log = logging.getLogger(__name__)
_dpapi_lock = threading.Lock()
_dpapi_dlls = None


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _make_blob(data: bytes) -> tuple[_DATA_BLOB, ctypes.Array]:
    buf = ctypes.create_string_buffer(data, len(data))
    return _DATA_BLOB(len(data), buf), buf


def _dpapi_available() -> bool:
    return sys.platform == "win32"


def _get_dpapi():
    """Returns cached (crypt32, kernel32) WinDLL handles with argtypes configured once."""
    global _dpapi_dlls
    dlls = _dpapi_dlls
    if dlls is None:
        with _dpapi_lock:
            dlls = _dpapi_dlls
            if dlls is None:
                crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
                kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
                crypt32.CryptProtectData.argtypes = [
                    ctypes.POINTER(_DATA_BLOB), wintypes.LPCWSTR, ctypes.POINTER(_DATA_BLOB),
                    ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_DATA_BLOB),
                ]
                crypt32.CryptProtectData.restype = wintypes.BOOL
                crypt32.CryptUnprotectData.argtypes = [
                    ctypes.POINTER(_DATA_BLOB), ctypes.POINTER(wintypes.LPWSTR), ctypes.POINTER(_DATA_BLOB),
                    ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_DATA_BLOB),
                ]
                crypt32.CryptUnprotectData.restype = wintypes.BOOL
                kernel32.LocalFree.argtypes = [ctypes.c_void_p]
                kernel32.LocalFree.restype = ctypes.c_void_p
                dlls = _dpapi_dlls = (crypt32, kernel32)
    return dlls


def protect(plaintext: str) -> str:
    """Encrypts plaintext for the current Windows user. Returns an encoded string."""
    if not plaintext:
        return ""
    if not _dpapi_available():
        return "plain:" + base64.b64encode(plaintext.encode("utf-8")).decode("ascii")
    crypt32, kernel32 = _get_dpapi()

    raw = plaintext.encode("utf-8")
    in_blob, _in_buf = _make_blob(raw)
    ent_blob, _ent_buf = _make_blob(_ENTROPY)
    out_blob = _DATA_BLOB()
    ok = crypt32.CryptProtectData(
        ctypes.byref(in_blob), "Murmur", ctypes.byref(ent_blob),
        None, None, _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out_blob),
    )
    if not ok:
        raise OSError(ctypes.get_last_error(), "CryptProtectData failed")
    try:
        encrypted = ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)
    return _PREFIX + base64.b64encode(encrypted).decode("ascii")


def unprotect(encoded: str) -> str | None:
    """Decrypts a value produced by protect(). Returns None if damaged or unreadable."""
    if not encoded:
        return ""
    try:
        if encoded.startswith("plain:"):
            return base64.b64decode(encoded[6:]).decode("utf-8")
        if not encoded.startswith(_PREFIX) or not _dpapi_available():
            return None
        cipher = base64.b64decode(encoded[len(_PREFIX):])
        crypt32, kernel32 = _get_dpapi()

        in_blob, _in_buf = _make_blob(cipher)
        ent_blob, _ent_buf = _make_blob(_ENTROPY)
        out_blob = _DATA_BLOB()
        ok = crypt32.CryptUnprotectData(
            ctypes.byref(in_blob), None, ctypes.byref(ent_blob),
            None, None, _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(out_blob),
        )
        if not ok:
            return None
        try:
            plain = ctypes.string_at(out_blob.pbData, out_blob.cbData)
        finally:
            kernel32.LocalFree(out_blob.pbData)
        return plain.decode("utf-8")
    except Exception:
        return None


def _read_store() -> dict:
    try:
        data = json.loads(FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (FileNotFoundError, OSError, ValueError):
        return {}


def _write_store(data: dict):
    FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        f.write(json.dumps(data, indent=2))
        f.flush()
        os.fsync(f.fileno())
    tmp.replace(FILE)


def get_api_keys() -> tuple[str, str]:
    """One store read per operation. Never cache decrypted keys between requests."""
    data = _read_store()
    return _groq_key(data), _gemini_key(data)


def get_groq_api_key() -> str:
    """Returns the decrypted Groq API key, or falls back to GROQ_API_KEY in the environment."""
    return _groq_key(_read_store())


def _groq_key(data: dict) -> str:
    enc = data.get("groq_api_key_enc")
    if isinstance(enc, str) and enc:
        val = unprotect(enc)
        return val.strip() if val else ""
    legacy = data.get("groq_api_key")
    if isinstance(legacy, str) and legacy.strip():
        clean = legacy.strip()
        try:
            set_groq_api_key(clean)
        except OSError:
            pass
        return clean
    return os.environ.get("GROQ_API_KEY", "").strip()


def set_groq_api_key(key: str):
    """Encrypts and stores the Groq API key (or removes it when blank)."""
    clean = (key or "").strip()
    data = _read_store()
    data.pop("groq_api_key", None)
    if clean:
        data["groq_api_key_enc"] = protect(clean)
    else:
        data.pop("groq_api_key_enc", None)
    _write_store(data)


def has_groq_api_key() -> bool:
    return bool(get_groq_api_key())


def mask_api_key(key: str) -> str:
    """Masks an API key for display (e.g. 'gsk_ab••••1234')."""
    k = (key or "").strip()
    if not k:
        return "Not set"
    if len(k) < 10:
        return "••••"
    return f"{k[:6]}••••{k[-4:]}"


def get_gemini_api_key() -> str:
    return _gemini_key(_read_store())


def _gemini_key(data: dict) -> str:
    encoded = data.get("gemini_api_key_enc")
    if encoded:
        return (unprotect(encoded) or "").strip()
    return os.environ.get("GEMINI_API_KEY", "").strip()


def set_gemini_api_key(key: str):
    data = _read_store()
    if key.strip():
        if not _dpapi_available():
            raise OSError("Windows encryption unavailable")
        data["gemini_api_key_enc"] = protect(key.strip())
    else:
        data.pop("gemini_api_key_enc", None)
    _write_store(data)
