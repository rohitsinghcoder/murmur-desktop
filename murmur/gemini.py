"""Gemini Transcribe REST and Live. Credentials only travel in TLS request headers."""
import base64
import http.client
import json
import queue
import threading
import time

import numpy as np
import websocket

from . import audio_encode, groq_client

HOST = "generativelanguage.googleapis.com"
MODEL = "gemini-transcribe-1"
LIVE = "gemini-transcribe-live-1"
SOCKET = f"wss://{HOST}/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"
POOL_MAX_AGE_S = 45.0
POOL_MAX_SIZE = 4
COMPRESSED_THRESHOLD_S = 5
LIVE_CHUNK_SAMPLES = 1600  # 100 ms at 16 kHz (2 x 50 ms mic blocks)


def config(language, smart, terms=(), selection=None):
    code = {"en": "en-IN", "hi": "hi-IN"}.get(language)
    options = {"mode": "SMART" if smart else "VERBATIM"}
    if code:
        options["languageCodes"] = [code]
    if terms:
        options["customVocabulary"] = list(terms)[:1000]
    if smart and selection:
        options["sourceText"] = selection
    return options


def _data(data):
    return base64.b64encode(data).decode("ascii")


class _SocketCloser:
    """Non-blocking CancelHandle target for WebSockets.

    Calling ws.close() from the Qt UI thread waits up to 3 s for a WebSocket close frame
    and races the worker thread on ssl.SSLSocket. Calling ws.shutdown() breaks out immediately.
    """

    def __init__(self, ws):
        self._ws = ws
        self._lock = threading.Lock()
        self._closed = False

    def close(self):
        with self._lock:
            if self._closed:
                return
            self._closed = True
        shutdown = getattr(self._ws, "shutdown", None)
        if callable(shutdown):
            try:
                shutdown()
                return
            except Exception:
                pass
        try:
            self._ws.close()
        except Exception:
            pass


class Client:
    def __init__(self):
        self.lock = threading.Lock()
        self.blocked_until = {}
        self.requests = 0
        self.streams = 0
        self._ssl_ctx = None
        self._pool: list[tuple[http.client.HTTPSConnection, float]] = []

    def _context(self):
        if self._ssl_ctx is None:
            self._ssl_ctx = groq_client.shared_ssl_context()
        return self._ssl_ctx

    def cooldown(self, model=MODEL):
        with self.lock:
            return max(0, int(self.blocked_until.get(model, 0) - time.monotonic() + 0.99))

    def reset(self):
        with self.lock:
            self.blocked_until.clear()

    def limited(self, model, seconds):
        with self.lock:
            self.blocked_until[model] = time.monotonic() + max(1, min(3600, seconds))

    def _has_fresh_conn(self) -> bool:
        now = time.monotonic()
        with self.lock:
            return any(now - ts <= POOL_MAX_AGE_S and conn.sock is not None for conn, ts in self._pool)

    def _borrow_conn(self, timeout_s: float) -> tuple[http.client.HTTPSConnection, bool]:
        now = time.monotonic()
        with self.lock:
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
        return http.client.HTTPSConnection(HOST, timeout=timeout_s, context=self._context()), False

    def _return_conn(self, conn: http.client.HTTPSConnection):
        if conn.sock is None:
            return
        with self.lock:
            if len(self._pool) < POOL_MAX_SIZE:
                self._pool.append((conn, time.monotonic()))
                return
        try:
            conn.close()
        except Exception:
            pass

    def preconnect(self, cancel):
        """Overlap DNS and TLS with speech. No HTTP request or credential is sent here."""
        if self.cooldown() or cancel.cancelled or self._has_fresh_conn():
            return
        conn = http.client.HTTPSConnection(HOST, timeout=4, context=self._context())
        try:
            cancel.attach(conn)
            conn.connect()
            groq_client.set_tcp_nodelay(conn.sock)
            cancel.detach(conn)
            if cancel.cancelled:
                conn.close()
                return
            self._return_conn(conn)
        except Exception:
            cancel.detach(conn)
            try:
                conn.close()
            except Exception:
                pass

    def _request(self, key, path, body=None, cancel=None):
        read_timeout = 30 if body else 10
        payload = json.dumps(body).encode() if body else None
        headers = {
            "x-goog-api-key": key,
            "Content-Type": "application/json",
            "Connection": "keep-alive",
        }
        method = "POST" if body else "GET"
        url_path = "/v1beta/models/" + path
        for attempt in range(2):
            if cancel and cancel.cancelled:
                raise groq_client.CancelledError("Cancelled")
            conn, reused = self._borrow_conn(read_timeout)
            try:
                if cancel:
                    cancel.attach(conn)
                if not reused:
                    conn.connect()
                    groq_client.set_tcp_nodelay(conn.sock)
                if conn.sock is not None:
                    conn.sock.settimeout(read_timeout)
                conn.timeout = read_timeout
                conn.request(method, url_path, payload, headers)
                response = conn.getresponse()
                data = response.read()
                status = response.status
                retry_hdr = response.getheader("retry-after", "") if status == 429 else ""
                resp_conn = (response.getheader("connection") or "").lower()
                keep_alive = resp_conn != "close" and not response.will_close
                if cancel:
                    cancel.detach(conn)
                if keep_alive and not (cancel and cancel.cancelled):
                    self._return_conn(conn)
                else:
                    conn.close()
            except groq_client.CancelledError:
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
                    raise groq_client.CancelledError("Cancelled") from None
                if reused and attempt == 0:
                    continue  # Stale keep-alive socket; retry once on a fresh connection.
                raise
            if status == 429:
                self.limited(MODEL, int(retry_hdr) if retry_hdr.isdigit() else 60)
            if status != 200:
                raise groq_client.HttpError(status, f"Google API HTTP {status}")
            return json.loads(data)
        raise RuntimeError("Google API request failed")

    def test_connection(self, key):
        if not key.strip():
            return False, "Enter a Google AI Studio key first."
        try:
            data = self._request(key, "?pageSize=1000")
            models = {m["name"].split("/")[-1] for m in data.get("models", [])}
            if MODEL not in models:
                return False, "Google accepted the key but Transcribe 1 is unavailable."
            return True, "Transcribe 1 and Live available." if LIVE in models else "Transcribe 1 available."
        except groq_client.HttpError as e:
            return False, f"Google rejected the request (HTTP {e.code}). Check key and project access."
        except Exception:
            return False, "Couldn’t reach Google. Check your connection."

    def transcribe(self, key, samples, options, cancel):
        if self.cooldown():
            raise groq_client.HttpError(429, "Google quota cooldown")
        if len(samples) > 16000 * COMPRESSED_THRESHOLD_S:
            encoded = audio_encode.encode_for_upload(
                audio_encode.PreparedAudio(samples, 0.0),
                16000,
                compressed_threshold_s=COMPRESSED_THRESHOLD_S,
            )
            mime_type, payload = encoded.mime_type, encoded.data
        else:
            mime_type, payload = "audio/wav", audio_encode.encode_wav(samples, 16000)
        body = {"contents": [{"parts": [{"inlineData": {"mimeType": mime_type, "data": _data(payload)}}]}],
                "generationConfig": {"audioTranscriptionConfig": options}}
        with self.lock:
            self.requests += 1
        response = self._request(key, MODEL + ":generateContent", body, cancel)
        result = response["candidates"][0]
        if result.get("finishReason") != "STOP":
            raise ValueError("Incomplete Gemini transcript")
        return "".join(p.get("text", "") for p in result["content"]["parts"] if not p.get("thought")).strip()

    def stream(self, key, options, frames, cancel):
        """One manual turn. Drain speculative responses concurrently with sending mic audio."""
        if self.cooldown(LIVE):
            raise groq_client.HttpError(429, "Google Live quota cooldown")
        with self.lock:
            self.streams += 1
        try:
            ws = websocket.create_connection(SOCKET, header={"x-goog-api-key": key}, timeout=10,
                                             redirect_limit=0, suppress_origin=True)
        except websocket.WebSocketBadStatusException as e:
            if e.status_code in (429, 503):
                self.limited(LIVE, 60)
            raise
        closer = _SocketCloser(ws)
        try:
            groq_client.set_tcp_nodelay(getattr(ws, "sock", None))
            cancel.attach(closer)
            setup = {"model": "models/" + LIVE, "generationConfig": {"responseModalities": ["TEXT"]},
                     "realtimeInputConfig": {"automaticActivityDetection": {"disabled": True}},
                     "inputAudioTranscription": options}
            ws.send(json.dumps({"setup": setup}))
            if "setupComplete" not in json.loads(ws.recv()):
                raise ValueError("Live setup failed")
            ws.settimeout(30)
            output = queue.Queue()
            ended = threading.Event()

            def receive():
                parts = []
                try:
                    while not cancel.cancelled:
                        event = json.loads(ws.recv())
                        if "error" in event or "goAway" in event:
                            if event.get("error", {}).get("code") == 429:
                                self.limited(LIVE, 60)
                            break
                        content = event.get("serverContent", {})
                        final = content.get("inputTranscription", {})
                        if final.get("text"):
                            parts.append(final["text"])
                        if content.get("turnComplete") or content.get("generationComplete"):
                            if ended.is_set():
                                output.put("".join(parts).strip())
                                return
                            break
                except Exception:
                    pass
                if not cancel.cancelled:
                    self.limited(LIVE, 30)
                output.put(None)

            threading.Thread(target=receive, daemon=True, name="murmur-live-receive").start()

            def send(item):
                ws.send(json.dumps({"realtimeInput": item}))

            buffered: list[np.ndarray] = []
            buffered_samples = 0

            def flush_audio():
                nonlocal buffered_samples
                if not buffered:
                    return
                chunk = buffered[0] if len(buffered) == 1 else np.concatenate(buffered)
                buffered.clear()
                buffered_samples = 0
                pcm = (np.clip(chunk, -1, 1) * 32767).astype("<i2").tobytes()
                send({"audio": {"data": _data(pcm), "mimeType": "audio/pcm;rate=16000"}})

            send({"activityStart": {}})
            while not cancel.cancelled and output.empty():
                try:
                    block = frames.get(timeout=0.2)
                except queue.Empty:
                    flush_audio()
                    continue
                if block is None:
                    flush_audio()
                    ended.set()
                    send({"activityEnd": {}})
                    break
                if len(block):
                    buffered.append(block)
                    buffered_samples += len(block)
                    if buffered_samples >= LIVE_CHUNK_SAMPLES:
                        flush_audio()
            if cancel.cancelled:
                raise groq_client.CancelledError("Cancelled")
            text = output.get(timeout=15)
            if not text:
                self.limited(LIVE, 30)
                raise ValueError("Live transcription incomplete")
            return text
        finally:
            cancel.detach(closer)
            closer.close()


default_client = Client()
