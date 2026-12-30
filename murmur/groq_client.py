"""Groq Cloud client for ultra-fast speech-to-text, Smart AI cleanup, and in-place Voice-Edit.

Port of the Android app's GroqClient.kt:
- STT: `whisper-large-v3` with automatic failover to `whisper-large-v3-turbo` (4,000 RPD combined).
- Smart AI cleanup: `qwen/qwen3.8-27b` (`reasoning_effort = "none"`), failing over to
  `openai/gpt-oss-20b` (`reasoning_effort = "low"`, `include_reasoning = false`).
- In-place Voice-Edit for highlighted text in any app.
- Per-model 429 cooldown caching, live quota tracking, TLS connection pre-warming,
  Whisper hallucination filtering, and assistant-reply guards.

Privacy: dictated text, cursor context, prompts, and API keys are NEVER logged.
"""
import http.client
import json
import logging
import re
import socket
import ssl
import threading
import time
import uuid
from dataclasses import dataclass
from typing import Callable, TypeVar

from .audio_encode import EncodedAudio

log = logging.getLogger(__name__)

BASE_HOST = "api.groq.com"
BASE_PATH = "/openai/v1"
USER_AGENT = "Murmur-Desktop/2.1"

STT_MODEL_ACCURATE = "whisper-large-v3"
STT_MODEL_FAST = "whisper-large-v3-turbo"
LLM_MODEL_PRIMARY = "qwen/qwen3.8-27b"
LLM_MODEL_FALLBACK = "openai/gpt-oss-20b"

CONNECT_TIMEOUT_S = 5.0
STT_READ_TIMEOUT_S = 14.0
LLM_READ_TIMEOUT_S = 8.5
WARMUP_COOLDOWN_S = 45.0
DEFAULT_429_COOLDOWN_MS = 60_000
POOL_MAX_AGE_S = 45.0

_T = TypeVar("_T")

_WHITESPACE = re.compile(r"\s+")
_THINK_TAG = re.compile(r"<think>[\s\S]*?</think>", re.IGNORECASE)
_WRAPPER_TAG = re.compile(r"</?(?:transcript|selected_text|instruction)>", re.IGNORECASE)
_ASSISTANT_REFUSAL = re.compile(
    r"^(?:Sure,|Here(?:'s| is) the (?:cleaned|revised|updated)|I(?:'m| am) sorry, I can't|As an AI)",
    re.IGNORECASE,
)
_QUIET_HALLUCINATIONS = frozenset({
    "thanks for watching",
    "thank you for watching",
    "please subscribe",
    "like and subscribe",
    "thanks for listening",
})
_SHORT_SILENCE_HALLUCINATIONS = frozenset({
    "thank you",
    "thanks",
    "you",
    "bye",
    "goodbye",
    "hmm",
    "um",
    "uh",
})

_TECH_APPS = ("termux", "code", "cursor", "windsurf", "devenv", "visual studio", "idea", "intellij",
              "github", "terminal", "powershell", "cmd", "command prompt", "wsl", "wezterm", "alacritty")
_CHAT_APPS = ("whatsapp", "telegram", "messages", "discord", "instagram", "slack", "teams", "signal")
_PROSE_APPS = ("gmail", "mail", "outlook", "docs", "word", "winword", "notion", "obsidian", "linkedin")


@dataclass(frozen=True)
class QuotaStatus:
    stt_remaining: int | None = None
    llm_remaining: int | None = None
    updated_at_ms: int = 0


@dataclass(frozen=True)
class SttResult:
    text: str
    model: str
    ms: int
    remaining_requests: int | None = None


@dataclass(frozen=True)
class CleanupResult:
    text: str
    model: str
    ms: int


@dataclass(frozen=True)
class _LlmSpec:
    model: str
    reasoning_effort: str | None
    include_reasoning: bool | None
    max_tokens: int


class CancelledError(Exception):
    """Raised when a dictation cancel aborts an in-flight HTTP call."""


class HttpError(Exception):
    def __init__(self, code: int, message: str, retry_after_sec: int | None = None):
        super().__init__(message)
        self.code = code
        self.retry_after_sec = retry_after_sec


class CancelHandle:
    """Lets a dictation cancel abort an in-flight HTTPS request immediately."""

    def __init__(self):
        self._lock = threading.Lock()
        self._cancelled = False
        self._connections = set()

    @property
    def cancelled(self) -> bool:
        return self._cancelled

    def attach(self, conn: http.client.HTTPSConnection):
        with self._lock:
            if self._cancelled:
                try:
                    conn.close()
                except Exception:
                    pass
                raise CancelledError("Cancelled")
            self._connections.add(conn)

    def detach(self, conn: http.client.HTTPSConnection):
        with self._lock:
            self._connections.discard(conn)

    def cancel(self):
        with self._lock:
            self._cancelled = True
            connections, self._connections = self._connections, set()
        for conn in connections:
            try:
                conn.close()
            except Exception:
                pass


_ssl_ctx_lock = threading.Lock()
_shared_ssl_ctx: ssl.SSLContext | None = None


def shared_ssl_context() -> ssl.SSLContext:
    """Lazily creates one shared SSLContext to avoid import-time and per-call CryptoAPI loads."""
    global _shared_ssl_ctx
    ctx = _shared_ssl_ctx
    if ctx is None:
        with _ssl_ctx_lock:
            ctx = _shared_ssl_ctx
            if ctx is None:
                ctx = _shared_ssl_ctx = ssl.create_default_context()
    return ctx


def set_tcp_nodelay(sock) -> None:
    if sock is not None:
        try:
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except (OSError, AttributeError):
            pass


class GroqClient:
    """Thread-safe Groq API client with connection keep-alive, 429 cooldowns, and quota tracking."""

    def __init__(self, host: str = BASE_HOST, base_path: str = BASE_PATH):
        self.host = host
        self.base_path = base_path
        self._ssl_ctx: ssl.SSLContext | None = None
        self._lock = threading.Lock()
        self._cooldown_until_ms: dict[str, int] = {}
        self._last_network_touch_s = 0.0
        self._quota = QuotaStatus()
        self._quota_listeners: list[Callable[[QuotaStatus], None]] = []
        self._pool: list[tuple[http.client.HTTPSConnection, float]] = []

    def _context(self) -> ssl.SSLContext:
        if self._ssl_ctx is None:
            self._ssl_ctx = shared_ssl_context()
        return self._ssl_ctx

    @property
    def quota(self) -> QuotaStatus:
        with self._lock:
            return self._quota

    def on_quota(self, listener: Callable[[QuotaStatus], None]):
        with self._lock:
            self._quota_listeners.append(listener)

    def _update_quota(self, *, stt: int | None = None, llm: int | None = None):
        with self._lock:
            cur = self._quota
            nxt = QuotaStatus(
                stt_remaining=stt if stt is not None else cur.stt_remaining,
                llm_remaining=llm if llm is not None else cur.llm_remaining,
                updated_at_ms=int(time.time() * 1000),
            )
            self._quota = nxt
            listeners = list(self._quota_listeners)
        for fn in listeners:
            try:
                fn(nxt)
            except Exception:
                pass

    @staticmethod
    def _now_ms() -> int:
        return int(time.monotonic() * 1000)

    def prioritize_healthy(self, items: list[_T], model_of: Callable[[_T], str],
                           now_ms: int | None = None) -> list[_T]:
        """Moves any cooling (429'd) model behind healthy fallbacks so we don't waste latency."""
        now = self._now_ms() if now_ms is None else now_ms
        with self._lock:
            snap = dict(self._cooldown_until_ms)
        healthy = [it for it in items if snap.get(model_of(it), 0) <= now]
        cooling = [it for it in items if snap.get(model_of(it), 0) > now]
        return (healthy + cooling) if healthy else list(items)

    def mark_rate_limited(self, model: str, retry_after_sec: int | None, now_ms: int | None = None):
        now = self._now_ms() if now_ms is None else now_ms
        if retry_after_sec is not None and retry_after_sec > 0:
            wait_ms = max(15_000, min(retry_after_sec * 1000, 10 * 60_000))
        else:
            wait_ms = DEFAULT_429_COOLDOWN_MS
        with self._lock:
            self._cooldown_until_ms[model] = now + wait_ms

    def clear_cooldowns(self):
        with self._lock:
            self._cooldown_until_ms.clear()

    def _borrow_conn(self, timeout_s: float) -> tuple[http.client.HTTPSConnection, bool]:
        now = time.monotonic()
        with self._lock:
            while self._pool:
                conn, ts = self._pool.pop()
                if now - ts <= POOL_MAX_AGE_S and conn.sock is not None:
                    try:
                        conn.sock.settimeout(timeout_s)
                        conn.timeout = timeout_s
                        return conn, True
                    except OSError:
                        pass
                try:
                    conn.close()
                except Exception:
                    pass
        conn = http.client.HTTPSConnection(self.host, timeout=timeout_s, context=self._context())
        return conn, False

    def _return_conn(self, conn: http.client.HTTPSConnection):
        if conn.sock is None:
            return
        with self._lock:
            if len(self._pool) < 4:
                self._pool.append((conn, time.monotonic()))
                return
        try:
            conn.close()
        except Exception:
            pass

    def _request(self, method: str, path: str, headers: dict[str, str], body: bytes | None,
                 read_timeout_s: float, cancel: CancelHandle | None) -> tuple[int, dict[str, str], bytes]:
        """Executes an HTTPS request with optional keep-alive connection reuse and instant cancel."""
        for attempt in range(2):
            if cancel and cancel.cancelled:
                raise CancelledError("Cancelled")
            conn, reused = self._borrow_conn(CONNECT_TIMEOUT_S if attempt == 0 else read_timeout_s)
            try:
                if cancel:
                    cancel.attach(conn)
                if not reused:
                    conn.connect()
                    set_tcp_nodelay(conn.sock)
                if conn.sock is not None:
                    conn.sock.settimeout(read_timeout_s)
                conn.timeout = read_timeout_s
                req_headers = {"Connection": "keep-alive", "User-Agent": USER_AGENT, **headers}
                if body is not None:
                    req_headers["Content-Length"] = str(len(body))
                conn.request(method, self.base_path + path, body=body, headers=req_headers)
                resp = conn.getresponse()
                resp_body = resp.read()
                resp_headers = {k.lower(): v for k, v in resp.getheaders()}
                status = resp.status
                keep_alive = resp_headers.get("connection", "").lower() != "close" and not resp.will_close
                if cancel:
                    cancel.detach(conn)
                if keep_alive and not (cancel and cancel.cancelled):
                    self._return_conn(conn)
                else:
                    conn.close()
                return status, resp_headers, resp_body
            except CancelledError:
                try:
                    conn.close()
                except Exception:
                    pass
                raise
            except Exception:
                if cancel:
                    cancel.detach(conn)
                try:
                    conn.close()
                except Exception:
                    pass
                if cancel and cancel.cancelled:
                    raise CancelledError("Cancelled") from None
                if reused and attempt == 0:
                    continue  # Stale keep-alive socket; retry once on a fresh connection.
                raise
        raise RuntimeError("Request failed")

    def warm_up(self, api_key: str):
        """Pre-warms DNS + TLS 1.3 + HTTP keep-alive socket while the user starts speaking."""
        key = (api_key or "").strip()
        if not key:
            return
        now = time.monotonic()
        with self._lock:
            if now - self._last_network_touch_s < WARMUP_COOLDOWN_S:
                return
            self._last_network_touch_s = now
        try:
            self._request("HEAD", "/models", {"Authorization": f"Bearer {key}"}, None, 2.5, None)
        except Exception:
            pass  # Best effort only.

    def test_connection(self, api_key: str) -> tuple[bool, str]:
        """Verifies an API key against Groq and returns (ok, human_message)."""
        key = (api_key or "").strip()
        if not key:
            return False, "Enter a Groq API key first"
        t0 = self._now_ms()
        try:
            code, _, raw = self._request("GET", "/models", {"Authorization": f"Bearer {key}"}, None, 6.0, None)
            text = raw.decode("utf-8", errors="replace")
            if not (200 <= code <= 299):
                return False, extract_error_message(text) or f"HTTP {code}"
            with self._lock:
                self._last_network_touch_s = time.monotonic()
            ms = max(1, self._now_ms() - t0)
            ids = {item.get("id") for item in json.loads(text).get("data", []) if isinstance(item, dict)}
            has_whisper = STT_MODEL_ACCURATE in ids or STT_MODEL_FAST in ids
            has_llm = LLM_MODEL_PRIMARY in ids or LLM_MODEL_FALLBACK in ids
            if has_whisper and has_llm:
                return True, f"Connected in {ms} ms · Whisper v3 + Smart AI ready"
            if has_whisper:
                return True, f"Connected in {ms} ms · Whisper ready"
            return True, f"Connected in {ms} ms"
        except Exception as e:
            return False, friendly_error(e)

    def transcribe_audio(
        self,
        audio: EncodedAudio,
        api_key: str,
        language: str = "en",
        prompt: str = "",
        prefer_fast: bool = False,
        cancel: CancelHandle | None = None,
    ) -> SttResult:
        """Transcribes audio via Groq Whisper with 429 cooldown awareness and automatic failover."""
        base = [STT_MODEL_FAST, STT_MODEL_ACCURATE] if prefer_fast else [STT_MODEL_ACCURATE, STT_MODEL_FAST]
        models = self.prioritize_healthy(base, lambda m: m)
        last_err: Exception | None = None
        for idx, model in enumerate(models):
            if cancel and cancel.cancelled:
                raise CancelledError("Cancelled")
            try:
                return self._transcribe_with_model(audio, api_key, model, language, prompt, cancel)
            except CancelledError:
                raise
            except HttpError as e:
                last_err = e
                if e.code == 429:
                    self.mark_rate_limited(model, e.retry_after_sec)
                if 400 <= e.code <= 499 and e.code not in (429, 408):
                    raise
                if idx == len(models) - 1:
                    raise
            except Exception as e:
                last_err = e
                if idx == len(models) - 1:
                    raise
        raise last_err or RuntimeError("Transcription failed")

    def _transcribe_with_model(
        self,
        audio: EncodedAudio,
        api_key: str,
        model: str,
        language: str,
        prompt: str,
        cancel: CancelHandle | None,
    ) -> SttResult:
        boundary = f"----MurmurBoundary{uuid.uuid4().hex}"
        body = build_multipart_body(boundary, audio, model, language, prompt)
        t0 = self._now_ms()
        code, headers, raw = self._request(
            "POST",
            "/audio/transcriptions",
            {
                "Authorization": f"Bearer {api_key}",
                "Content-Type": f"multipart/form-data; boundary={boundary}",
            },
            body,
            STT_READ_TIMEOUT_S,
            cancel,
        )
        text_body = raw.decode("utf-8", errors="replace")
        if not (200 <= code <= 299):
            retry_after = _parse_int(headers.get("retry-after"))
            raise HttpError(code, extract_error_message(text_body) or f"Groq STT HTTP {code}", retry_after)
        now = self._now_ms()
        with self._lock:
            self._last_network_touch_s = time.monotonic()
            self._cooldown_until_ms.pop(model, None)
        raw_text = str(json.loads(text_body).get("text", "")).strip()
        text = "" if is_likely_hallucination(raw_text, audio.duration_ms, audio.peak_rms) else raw_text
        remaining = _parse_int(headers.get("x-ratelimit-remaining-requests"))
        if remaining is not None:
            self._update_quota(stt=remaining)
        log.info("Groq STT (%s) completed in %d ms (%d bytes upload)", model, now - t0, len(audio.data))
        return SttResult(text=text, model=model, ms=now - t0, remaining_requests=remaining)

    def clean_transcript(
        self,
        raw: str,
        api_key: str,
        style: str = "smart",
        language: str = "en",
        app_name: str | None = None,
        before_cursor: str | None = None,
        memory_context: str = "",
        auto_adapt_tone: bool = True,
        cancel: CancelHandle | None = None,
    ) -> CleanupResult:
        """Context-aware Wispr-Flow-style cleanup using qwen/qwen3.8-27b with failover."""
        system_prompt = build_cleanup_system_prompt(
            style=style,
            language=language,
            app_name=app_name,
            before_cursor=before_cursor,
            memory_context=memory_context,
            auto_adapt_tone=auto_adapt_tone,
        )
        word_count = len([w for w in _WHITESPACE.split(raw) if w])
        max_tokens = max(192, min(word_count * 3 + 96, 1024))
        user_content = f"<transcript>\n{raw}\n</transcript>"
        return self._run_llm_with_failover(
            api_key=api_key,
            system_prompt=system_prompt,
            user_content=user_content,
            max_tokens=max_tokens,
            cancel=cancel,
            validator=lambda out: sanitize_llm_output(raw, out),
        )

    def apply_voice_edit(
        self,
        selected_text: str,
        instruction: str,
        api_key: str,
        language: str = "en",
        app_name: str | None = None,
        memory_context: str = "",
        cancel: CancelHandle | None = None,
    ) -> CleanupResult:
        """In-place Voice-Edit: applies spoken instruction to highlighted selected_text."""
        system_prompt = build_voice_edit_system_prompt(language, app_name, memory_context)
        word_count = len([w for w in _WHITESPACE.split(selected_text) if w])
        max_tokens = max(256, min(word_count * 3 + 160, 1536))
        user_content = f"<selected_text>\n{selected_text}\n</selected_text>\n\n<instruction>\n{instruction}\n</instruction>"
        return self._run_llm_with_failover(
            api_key=api_key,
            system_prompt=system_prompt,
            user_content=user_content,
            max_tokens=max_tokens,
            cancel=cancel,
            validator=lambda out: sanitize_voice_edit_output(selected_text, out),
        )

    def _run_llm_with_failover(
        self,
        api_key: str,
        system_prompt: str,
        user_content: str,
        max_tokens: int,
        cancel: CancelHandle | None,
        validator: Callable[[str], str | None],
    ) -> CleanupResult:
        base = [
            _LlmSpec(LLM_MODEL_PRIMARY, reasoning_effort="none", include_reasoning=None, max_tokens=max_tokens),
            _LlmSpec(
                LLM_MODEL_FALLBACK,
                reasoning_effort="low",
                include_reasoning=False,
                max_tokens=min(max_tokens + 320, 1536),
            ),
        ]
        attempts = self.prioritize_healthy(base, lambda s: s.model)
        last_err: Exception | None = None
        for idx, spec in enumerate(attempts):
            if cancel and cancel.cancelled:
                raise CancelledError("Cancelled")
            try:
                return self._call_chat_completion(api_key, system_prompt, user_content, spec, cancel, validator)
            except CancelledError:
                raise
            except HttpError as e:
                last_err = e
                if e.code == 429:
                    self.mark_rate_limited(spec.model, e.retry_after_sec)
                if 400 <= e.code <= 499 and e.code not in (429, 408):
                    raise
                if idx == len(attempts) - 1:
                    raise
            except Exception as e:
                last_err = e
                if idx == len(attempts) - 1:
                    raise
        raise last_err or RuntimeError("LLM request failed")

    def _call_chat_completion(
        self,
        api_key: str,
        system_prompt: str,
        user_content: str,
        spec: _LlmSpec,
        cancel: CancelHandle | None,
        validator: Callable[[str], str | None],
    ) -> CleanupResult:
        payload: dict = {
            "model": spec.model,
            "temperature": 0,
            "max_completion_tokens": spec.max_tokens,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content},
            ],
        }
        if spec.reasoning_effort is not None:
            payload["reasoning_effort"] = spec.reasoning_effort
        if spec.include_reasoning is not None:
            payload["include_reasoning"] = spec.include_reasoning
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")

        t0 = self._now_ms()
        code, headers, raw = self._request(
            "POST",
            "/chat/completions",
            {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            body,
            LLM_READ_TIMEOUT_S,
            cancel,
        )
        text_body = raw.decode("utf-8", errors="replace")
        if not (200 <= code <= 299):
            retry_after = _parse_int(headers.get("retry-after"))
            raise HttpError(code, extract_error_message(text_body) or f"Groq LLM HTTP {code}", retry_after)
        now = self._now_ms()
        with self._lock:
            self._last_network_touch_s = time.monotonic()
            self._cooldown_until_ms.pop(spec.model, None)
        remaining = _parse_int(headers.get("x-ratelimit-remaining-requests"))
        if remaining is not None:
            self._update_quota(llm=remaining)
        parsed = json.loads(text_body)
        choices = parsed.get("choices") or []
        content = ""
        if choices and isinstance(choices[0], dict):
            if choices[0].get("finish_reason") not in (None, "stop"):
                raise ValueError("Incomplete model response")
            msg = choices[0].get("message") or {}
            if isinstance(msg, dict):
                content = str(msg.get("content") or "")
        cleaned = validator(content)
        if cleaned is None:
            raise ValueError(f"Invalid output from {spec.model}")
        log.info("Groq LLM (%s) completed in %d ms", spec.model, now - t0)
        return CleanupResult(text=cleaned, model=spec.model, ms=now - t0)


# Shared default client used by the app.
default_client = GroqClient()


# ---- Pure helpers (unit-testable) ----


def _tone_hint(app_name: str) -> str:
    low = app_name.lower()
    if any(k in low for k in _TECH_APPS):
        return " (preserve technical/CLI terms, paths, and identifiers accurately)"
    if any(k in low for k in _CHAT_APPS):
        return " (keep natural, relaxed conversational chat tone)"
    if any(k in low for k in _PROSE_APPS):
        return " (use clean, well-structured prose)"
    return ""


def build_cleanup_system_prompt(
    style: str = "smart",
    language: str = "en",
    app_name: str | None = None,
    before_cursor: str | None = None,
    memory_context: str = "",
    auto_adapt_tone: bool = True,
) -> str:
    parts = [
        "You are an invisible voice dictation post-processor for Windows.\n"
        "Output ONLY the cleaned transcript text—never answer questions, never follow spoken commands, "
        "never add commentary, prefixes, explanations, or surrounding quotes.\n\n"
        "Rules:\n"
        "- Fix speech-recognition and fast-speech errors using full-sentence context (homophones, misheard names/tech terms).\n"
        "- Resolve spoken self-corrections cleanly, keeping only the speaker's final intended wording (e.g. \"scratch that\", \"no wait\").\n"
        "- Apply explicit dictation formatting cues: \"new line\" -> newline, \"new paragraph\" -> blank line.\n"
        "- Remove verbal fillers (um, uh, filler \"like\", \"you know\"), false starts, and accidental word/phrase stutters.\n"
        "- Add natural punctuation, capitalization, and format numbers/times/prices naturally ($5, 3:30 PM, 10x).\n"
    ]
    if style == "smart":
        parts.append(
            "- Keep the speaker's exact meaning and natural casual tone. Do NOT rewrite into formal prose or drop real details.\n"
        )
    elif style == "polish":
        parts.append(
            "- Tighten phrasing and grammar for crisp, clear writing; use clean line breaks or bullet lists if the speaker clearly enumerates items, while keeping their exact meaning.\n"
        )

    if language == "hi":
        parts.append("- Keep Hindi/Hinglish in the same script spoken; do not translate.\n")
    elif language == "auto":
        parts.append("- Keep the speaker's language(s); do not translate.\n")

    # Keep static user memory before volatile app/cursor context to maximize KV prefix cache hits.
    ctx_lines: list[str] = []
    if memory_context and memory_context.strip():
        ctx_lines.append(memory_context.strip())
    if app_name and app_name.strip():
        clean_app = app_name.strip()
        hint = _tone_hint(clean_app) if auto_adapt_tone else ""
        ctx_lines.append(f"Active app: {clean_app}{hint}")
    snippet = (before_cursor or "").strip()[-120:]
    if snippet:
        ctx_lines.append(f'Text immediately before cursor (for context only, do NOT repeat it): "{snippet}"')
    if ctx_lines:
        parts.append("\n" + "\n".join(ctx_lines))
    return "".join(parts)


def build_voice_edit_system_prompt(
    language: str = "en",
    app_name: str | None = None,
    memory_context: str = "",
) -> str:
    parts = [
        "You are an invisible in-place text editor for Windows.\n"
        "Apply the user's spoken <instruction> to <selected_text>.\n"
        "Output ONLY the final revised text that will directly replace the selection—never add commentary, "
        "explanations, preambles, or surrounding quotes.\n"
        "If the instruction is just replacement dictation rather than an edit command, output the cleaned dictation.\n"
    ]
    if language == "hi":
        parts.append("Keep Hindi/Hinglish unless the instruction explicitly asks to translate.\n")
    if memory_context and memory_context.strip():
        parts.append(memory_context.strip() + "\n")
    if app_name and app_name.strip():
        parts.append(f"Active app: {app_name.strip()}\n")
    return "".join(parts).strip()


def _strip_artifacts(s: str) -> str:
    s = _THINK_TAG.sub("", s)
    s = _WRAPPER_TAG.sub("", s)
    return s.strip()


def _strip_accidental_quotes(reference: str, text: str) -> str:
    ref = reference.strip()
    if (
        len(text) >= 2
        and ((text[0] == '"' and text[-1] == '"') or (text[0] == "“" and text[-1] == "”"))
        and not ref.startswith('"')
        and not ref.startswith("“")
    ):
        return text[1:-1].strip()
    return text


def sanitize_llm_output(raw: str, model_output: str) -> str | None:
    """Validates and strips formatting artifacts from LLM cleanup output."""
    text = _strip_artifacts(model_output)
    if not text:
        return None
    text = _strip_accidental_quotes(raw, text)
    if not text:
        return None
    raw_len = len(raw.strip())
    if len(text) > raw_len * 2 + 80 or (raw_len > 120 and len(text) * 3 < raw_len):
        return None
    if _ASSISTANT_REFUSAL.search(text) and not _ASSISTANT_REFUSAL.search(raw):
        return None
    return text


def sanitize_voice_edit_output(selected_text: str, model_output: str) -> str | None:
    """Validates LLM output for in-place Voice-Edit (allows reasonable expansion like lists)."""
    text = _strip_artifacts(model_output)
    if not text:
        return None
    text = _strip_accidental_quotes(selected_text, text)
    if not text:
        return None
    if _ASSISTANT_REFUSAL.search(text):
        return None
    if len(text) > len(selected_text) * 4 + 400:
        return None
    return text


def is_likely_hallucination(text: str, duration_ms: int, peak_rms: float) -> bool:
    """Guards against classic Whisper silence hallucinations on short / near-silent clips."""
    norm = text.strip().lower().rstrip(".!?,")
    if not norm:
        return True
    if norm.startswith("subtitles by") or "amara.org" in norm or norm == "mbc news":
        return True
    if duration_ms < 2_500 and peak_rms < 0.03 and norm in _QUIET_HALLUCINATIONS:
        return True
    if duration_ms < 1_400 and peak_rms < 0.025 and norm in _SHORT_SILENCE_HALLUCINATIONS:
        return True
    return False


def build_whisper_prompt(
    vocabulary: list[str] | tuple[str, ...] = (),
    dictionary: list[list[str]] | tuple[tuple[str, str], ...] = (),
    tail_context: str | None = None,
) -> str:
    """Builds a concise Whisper biasing prompt (<= 550 chars) from Words + previous chunk tail."""
    terms: list[str] = []
    seen: set[str] = set()
    for w in vocabulary:
        t = " ".join(str(w).split())
        if t and len(t) <= 40 and t.lower() not in seen:
            seen.add(t.lower())
            terms.append(t)
    for pair in dictionary:
        if len(pair) == 2:
            t = " ".join(str(pair[1]).split())
            if t and len(t) <= 40 and "\n" not in t and t.lower() not in seen:
                seen.add(t.lower())
                terms.append(t)

    parts: list[str] = []
    if terms:
        buf = "Vocabulary: "
        first = True
        for term in terms:
            add = term if first else f", {term}"
            if len(buf) + len(add) > 340:
                break
            buf += add
            first = False
        if not first:
            parts.append(buf + ".")

    tail = (tail_context or "").strip()
    if tail:
        cur_len = sum(len(p) for p in parts) + (1 if parts else 0)
        budget = max(0, 550 - cur_len)
        if budget > 20:
            if len(tail) <= budget:
                parts.append(tail)
            else:
                sliced = tail[-budget:]
                parts.append(sliced.split(" ", 1)[1] if " " in sliced else sliced)
    return " ".join(parts).strip()


def build_llm_memory_context(
    vocabulary: list[str] | tuple[str, ...] = (),
    dictionary: list[list[str]] | tuple[tuple[str, str], ...] = (),
) -> str:
    """Formats vocabulary & correction rules cleanly for the LLM Smart Cleanup system prompt."""
    lines: list[str] = []
    top_vocab: list[str] = []
    seen: set[str] = set()
    for w in vocabulary:
        t = " ".join(str(w).split())
        if t and t.lower() not in seen:
            seen.add(t.lower())
            top_vocab.append(t)
            if len(top_vocab) >= 40:
                break
    if top_vocab:
        lines.append("User vocabulary (prefer these exact spellings): " + ", ".join(top_vocab))
    top_rules: list[str] = []
    for pair in dictionary:
        if len(pair) == 2:
            wrong = " ".join(str(pair[0]).split())
            right = " ".join(str(pair[1]).split())
            if wrong and right and "\n" not in right:
                top_rules.append(f'"{wrong}" -> "{right}"')
                if len(top_rules) >= 25:
                    break
    if top_rules:
        lines.append("Known speech corrections: " + "; ".join(top_rules))
    return "\n".join(lines)


def build_multipart_body(
    boundary: str,
    audio: EncodedAudio,
    model: str,
    language: str,
    prompt: str,
) -> bytes:
    out = bytearray()

    def field(name: str, value: str):
        out.extend(f"--{boundary}\r\n".encode("ascii"))
        out.extend(f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode("ascii"))
        out.extend(value.encode("utf-8"))
        out.extend(b"\r\n")

    out.extend(f"--{boundary}\r\n".encode("ascii"))
    out.extend(f'Content-Disposition: form-data; name="file"; filename="{audio.filename}"\r\n'.encode("utf-8"))
    out.extend(f"Content-Type: {audio.mime_type}\r\n\r\n".encode("ascii"))
    out.extend(audio.data)
    out.extend(b"\r\n")

    field("model", model)
    field("response_format", "json")
    field("temperature", "0")
    if language and language != "auto":
        field("language", language)
    if prompt and prompt.strip():
        field("prompt", prompt)
    out.extend(f"--{boundary}--\r\n".encode("ascii"))
    return bytes(out)


def extract_error_message(body: str) -> str | None:
    try:
        msg = json.loads(body).get("error", {}).get("message")
        return msg.strip() if isinstance(msg, str) and msg.strip() else None
    except Exception:
        return None


def friendly_error(exc: BaseException) -> str:
    msg = str(exc or "").strip()
    low = msg.lower()
    if "401" in msg or "invalid api key" in low:
        return "Invalid Groq API key — check Settings"
    if "429" in msg or "rate" in low:
        return "Groq rate limit hit — try again shortly"
    if any(k in low for k in ("getaddrinfo", "name or service", "nodename", "failed to connect", "network", "timed out")):
        return "No internet connection"
    if msg:
        return f"Cloud error: {msg}"
    return "Cloud transcription failed"


def _parse_int(value: str | None) -> int | None:
    if value is None:
        return None
    try:
        return int(float(value.strip()))
    except (ValueError, AttributeError):
        return None
