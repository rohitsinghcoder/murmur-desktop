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


class Client:
    def __init__(self):
        self.lock = threading.Lock()
        self.blocked_until = {}
        self.requests = 0
        self.streams = 0
        self._warm = None

    def cooldown(self, model=MODEL):
        with self.lock:
            return max(0, int(self.blocked_until.get(model, 0) - time.monotonic() + 0.99))

    def reset(self):
        with self.lock:
            self.blocked_until.clear()

    def limited(self, model, seconds):
        with self.lock:
            self.blocked_until[model] = time.monotonic() + max(1, min(3600, seconds))

    def preconnect(self, cancel):
        """Overlap DNS and TLS with speech. No HTTP request or credential is sent here."""
        if self.cooldown() or cancel.cancelled:
            return
        conn = http.client.HTTPSConnection(HOST, timeout=4)
        try:
            cancel.attach(conn)
            conn.connect()
            cancel.detach(conn)
            if cancel.cancelled:
                conn.close()
                return
            with self.lock:
                previous, self._warm = self._warm, (conn, time.monotonic())
            if previous:
                previous[0].close()
        except Exception:
            cancel.detach(conn)
            conn.close()

    def _take_warm(self):
        with self.lock:
            warm, self._warm = self._warm, None
        if warm:
            conn, when = warm
            if time.monotonic() - when < 20 and conn.sock:
                conn.timeout = 30
                conn.sock.settimeout(30)
                return conn
            conn.close()
        return None

    def _request(self, key, path, body=None, cancel=None):
        conn = (self._take_warm() if body else None) or http.client.HTTPSConnection(HOST, timeout=30 if body else 10)
        if cancel:
            cancel.attach(conn)
        try:
            conn.request("POST" if body else "GET", "/v1beta/models/" + path,
                         json.dumps(body).encode() if body else None,
                         {"x-goog-api-key": key, "Content-Type": "application/json"})
            response = conn.getresponse()
            data = response.read()
            if response.status == 429:
                retry = response.getheader("retry-after", "")
                self.limited(MODEL, int(retry) if retry.isdigit() else 60)
            if response.status != 200:
                raise groq_client.HttpError(response.status, f"Google API HTTP {response.status}")
            return json.loads(data)
        finally:
            if cancel:
                cancel.detach(conn)
            conn.close()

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
        wav = audio_encode.encode_wav(samples, 16000)
        body = {"contents": [{"parts": [{"inlineData": {"mimeType": "audio/wav", "data": _data(wav)}}]}],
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
        try:
            cancel.attach(ws)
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

            send({"activityStart": {}})
            while not cancel.cancelled and output.empty():
                try:
                    block = frames.get(timeout=0.2)
                except queue.Empty:
                    continue
                if block is None:
                    ended.set()
                    send({"activityEnd": {}})
                    break
                pcm = (np.clip(block, -1, 1) * 32767).astype("<i2").tobytes()
                send({"audio": {"data": _data(pcm), "mimeType": "audio/pcm;rate=16000"}})
            if cancel.cancelled:
                raise groq_client.CancelledError("Cancelled")
            text = output.get(timeout=15)
            if not text:
                self.limited(LIVE, 30)
                raise ValueError("Live transcription incomplete")
            return text
        finally:
            cancel.detach(ws)
            ws.shutdown()


default_client = Client()
