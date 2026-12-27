"""Provider selection, progressive transcription and per-segment recovery."""
import queue
from dataclasses import dataclass
from concurrent.futures import Future

import numpy as np

from . import audio_encode, gemini, groq_client, pipeline
from .audio import SR, db


def route(cfg):
    """Automatic is an explicit opt-in to both configured services. Manual modes stay pinned."""
    if not cfg or cfg.get("private_mode") or cfg.get("engine_mode") != "hybrid":
        return "offline"
    choice = cfg.get("provider", "groq")
    google = bool(cfg.get("gemini_key"))
    groq = bool(cfg.get("api_key"))
    if choice == "auto":
        if google and not gemini.default_client.cooldown() and (
            not groq or cfg.get("language", "en") != "en" or cfg.get("cleanup_style") == "smart"
        ):
            return "gemini"
        return "groq" if groq else "offline"
    if choice == "live" and google and gemini.default_client.cooldown(gemini.LIVE):
        return "gemini"
    if choice in ("live", "gemini"):
        return choice if google else "offline"
    return "groq" if groq else "offline"


def terms_for(cfg):
    # Newly learned items are appended in settings. Spend limited prompt space on these first.
    learned = set(cfg.get("learned_words", ()))
    items = [*reversed(cfg.get("vocabulary", ())), *(v for _, v in reversed(cfg.get("dictionary", ())))]
    ranked = sorted(dict.fromkeys(items), key=lambda x: x not in learned)
    return [x for x in ranked if len(x) <= 80 and "\n" not in x and x.strip()][:1000]


def use_smart(cfg):
    # Neither Smart service can independently switch off each rewriting rule.
    return cfg.get("cleanup_style") != "exact" and all(
        cfg.get(k, True) for k in ("remove_fillers", "digits", "voice_commands")
    )


@dataclass
class Result:
    text: str
    label: str
    source: str
    edit: bool = False


def options(cfg, selection):
    return gemini.config(cfg.get("language"), use_smart(cfg) or bool(selection),
                         terms_for(cfg), selection)


def recognize(samples, cfg, provider, cancel, client, selection=None, hint=None):
    if cancel.cancelled:
        raise groq_client.CancelledError("Cancelled")
    audio = audio_encode.trim_and_normalize(samples, SR)
    if not audio.samples.size:
        return Result("", "", "")
    if provider != "groq":
        opts = options(cfg, selection)
        text = gemini.default_client.transcribe(cfg["gemini_key"], audio.samples, opts, cancel)
        return Result(text, "Gemini Transcribe 1 · " + opts["mode"].title(), "Gemini", bool(selection))
    language = cfg.get("language", "en")
    prompt = groq_client.build_whisper_prompt(terms_for(cfg), cfg.get("dictionary", ()), hint)
    response = client.transcribe_audio(
        audio=audio_encode.encode_for_upload(audio, SR), api_key=cfg["api_key"],
        language="auto" if language == "hinglish" else language, prompt=prompt,
        prefer_fast=cfg.get("cloud_model") == "fast", cancel=cancel,
    )
    label = "Turbo" if response.model == groq_client.STT_MODEL_FAST else "Whisper v3"
    return Result(response.text, "Cloud · " + label, "Cloud")


def finalize(parts, cfg, client, cancel, app=None, before=None, selection=None):
    """Run personal rules once, after combining the results in capture order."""
    parts = [p for p in parts if p.text.strip()]
    if not parts:
        return Result("", "", "")
    raw = " ".join(p.text.strip() for p in parts)
    lang = cfg.get("language", "en")
    style = cfg.get("cleanup_style", "smart")
    label = " + ".join(dict.fromkeys(p.label for p in parts))
    sources = {p.source for p in parts}
    source = parts[0].source if len(sources) == 1 else "Mixed"
    if cancel.cancelled:
        raise groq_client.CancelledError("Cancelled")
    if style == "exact":
        return Result(raw, label, source)
    if source == "Cloud" and (selection or use_smart(cfg)):
        memory = groq_client.build_llm_memory_context(terms_for(cfg), list(reversed(cfg.get("dictionary", ()))))
        args = dict(api_key=cfg["api_key"], language=lang, app_name=app, memory_context=memory, cancel=cancel)
        if selection:
            raw = client.apply_voice_edit(selected_text=selection, instruction=raw, **args).text
        else:
            try:
                # Bound the output required per request. Never replace a good transcript with a
                # partial completion, even if one of several cleanup calls fails.
                cleaned = []
                for part in parts:
                    if len(part.text.split()) > 300:
                        raise ValueError("Use local formatting for long paragraphs")
                    result = client.clean_transcript(raw=part.text, style=style, before_cursor=before,
                                                     auto_adapt_tone=cfg.get("auto_adapt_tone", True), **args)
                    cleaned.append(result.text)
                    before = result.text[-120:]
                raw = " ".join(cleaned)
                label += " + " + style.title()
            except groq_client.CancelledError:
                raise
            except Exception:
                return Result(pipeline.process(raw, cfg, lang), label + " · Local cleanup", source)
    if selection:
        if source != "Cloud" and not all(p.edit for p in parts):
            raise ValueError("Incomplete edit")
        return Result(pipeline.apply_user_rules(raw, {**cfg, "snippets": []}),
                      label + " · Voice Edit", "Voice Edit", True)
    if use_smart(cfg) and source in ("Cloud", "Gemini"):
        return Result(pipeline.format_smart(raw, cfg, lang), label, source)
    return Result(pipeline.process(raw, cfg, lang), label, source)


@dataclass
class Segment:
    _audio: np.ndarray | list[np.ndarray]
    future: Future
    result: Result | None = None

    @property
    def audio(self) -> np.ndarray:
        # Live already sent these blocks. Only join them if recovery needs a clip.
        if isinstance(self._audio, list):
            self._audio = np.concatenate(self._audio)
        return self._audio


class CloudSession:
    """Keep every range until delivery. A single failed request never discards good neighbours."""
    def __init__(self, cfg, client, pool, cancel, local, *, provider=None):
        self.cfg, self.client, self.pool, self.cancel = cfg, client, pool, cancel
        self.local = local
        self.provider = provider or route(cfg)
        self.frames = []
        self.samples = self.quiet = 0
        self.segments = []
        self.live = self.future = None
        self.selection = self.context = self.before = None
        self.on_edit = None

    def read_context(self, wait=False):
        if self.context is None or not (wait or self.context.done()):
            return
        try:
            ctx = self.context.result(timeout=0.15)
            self.before = ctx.before_cursor
            if ctx.selected_text and not self.segments and self.live is None:
                self.selection = ctx.selected_text
                self.on_edit(True)
        except Exception:
            pass
        finally:
            self.context = None

    def add(self, frame, volume=None):
        self.read_context()
        self.frames.append(frame)
        self.samples += len(frame)
        if volume is None:
            volume = db(frame)
        self.quiet = self.quiet + len(frame) if volume < -42 else 0
        # Wait briefly for selection detection before opening the socket.
        if self.context is not None and self.samples >= SR // 2:
            self.context = None  # A slow application must not buffer minutes of microphone data before streaming.
        if self.provider == "live" and self.samples >= SR // 4 and self.context is None:
            if self.live is None:
                self.live = queue.Queue()
                self.future = self.pool.submit(gemini.default_client.stream, self.cfg["gemini_key"],
                                               options(self.cfg, self.selection), self.live, self.cancel)
                self.live.put(np.concatenate(self.frames))
            else:
                self.live.put(frame)
        # Standard Gemini is billed and rate-limited per request. Most dictations fit in
        # one call. Prefer gaps, with a hard ceiling for uninterrupted speech.
        early, late, limit = (60, 90, 120) if self.provider == "gemini" else (18, 30, 45)
        if not self.selection and (self.samples >= limit * SR or
                                   (self.samples >= early * SR and self.quiet >= 0.65 * SR) or
                                   (self.samples >= late * SR and self.quiet >= 0.25 * SR)):
            self.flush()

    def flush(self):
        if not self.frames:
            return
        if self.live is not None:
            self.live.put(None)
            future = self.future
            audio = self.frames
        else:
            audio = np.concatenate(self.frames)
            hint = None
            if self.segments and self.provider == "groq":
                previous = self.segments[-1].future
                if previous.done() and not previous.cancelled() and previous.exception() is None:
                    hint = previous.result().text[-140:]
            future = self.pool.submit(recognize, audio, self.cfg, self.provider, self.cancel, self.client,
                                      self.selection, hint)
        self.segments.append(Segment(audio, future))
        self.frames = []
        self.samples = self.quiet = 0
        self.live = self.future = None

    def abort(self):
        if self.live is not None:
            self.live.put(None)
        for segment in self.segments:
            segment.future.cancel()

    def recover(self, audio, error):
        if self.cancel.cancelled:
            raise groq_client.CancelledError("Cancelled")
        if self.provider == "live":
            try:
                return recognize(audio, self.cfg, "gemini", self.cancel, self.client, self.selection)
            except groq_client.CancelledError:
                raise
            except Exception:
                pass
        if self.selection:
            raise error
        other = "groq" if self.provider == "gemini" else "gemini"
        credential = self.cfg.get("api_key" if other == "groq" else "gemini_key")
        if self.cfg.get("provider") == "auto" and credential:
            try:
                return recognize(audio, self.cfg, other, self.cancel, self.client)
            except groq_client.CancelledError:
                raise
            except Exception:
                pass
        if self.local:
            try:
                raw, model = self.local(audio, self.cfg)
                if raw.strip():
                    return Result(raw, "Offline fallback · " + model, "Offline fallback")
            except Exception:
                pass
        raise error

    def finish(self, app=None, before=None):
        self.read_context(wait=True)
        self.flush()
        errors = []
        for seg in self.segments:
            if self.cancel.cancelled:
                raise groq_client.CancelledError("Cancelled")
            try:
                part = seg.future.result()
                if isinstance(part, str):
                    part = Result(part, "Gemini Live 1", "Gemini", bool(self.selection))
                if not part.text.strip() and len(self.segments) > 1 and part.label:
                    raise ValueError("Empty segment in a longer recording")
                seg.result = part
            except Exception as exc:
                try:
                    seg.result = self.recover(seg.audio, exc)
                except Exception as err:
                    errors.append(err)
        if errors:
            raise errors[0]
        return finalize([s.result for s in self.segments], self.cfg, self.client, self.cancel,
                        app, before or self.before, self.selection)
