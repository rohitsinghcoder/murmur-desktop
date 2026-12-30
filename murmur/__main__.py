"""Murmur for Windows: hold the hotkey, speak, release, and your words are typed into the focused app.

    python -m murmur                 # opens the window
    python -m murmur --background    # starts in the tray (used when starting with Windows)
"""
import os

# Before numpy is imported: its OpenBLAS otherwise reserves ~350 MB and a thread per core at
# start, for matrix maths Murmur never does.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

import ctypes
import getpass
import logging
import sys
import threading
import time
import traceback

from qtpy.QtCore import QObject, QTimer, Signal
from qtpy.QtGui import QAction, QFont
from qtpy.QtNetwork import QLocalServer, QLocalSocket
from qtpy.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from . import (dictation, engine, fixes, gemini, groq_client, providers, history, hotkey, inserter, learn, logfile,
               model_download, pipeline, retry_cache, secrets, settings, sounds, spacing, vocabulary)
from .pill import Pill
from .ui import style
from .ui.window import MainWindow  # imports Qt WebEngine, which must happen before QApplication

INSTANCE = f"MurmurDesktop-{getpass.getuser()}"
log = logging.getLogger("murmur.app")
# A dictation shorter than this that heard nothing was most likely a stray press: no message.
NOTHING_HEARD_MIN_MS = 600
# Dictations in the tray's Recent menu, and how much of each it shows.
RECENT = 5
# Minutes the closed window is kept before it's released, and (with "save_memory" on) minutes
# without dictating before the speech model is unloaded. It loads again while you speak.
RELEASE_WINDOW_MIN = 5
IDLE_UNLOAD_MIN = 10
RECENT_CHARS = 48
# How often the resting bar looks for a fullscreen window (a video, a game) to step aside for.
FULLSCREEN_CHECK_MS = 1000


class App(QObject):
    # Signals carry events from background threads (hook, mic, decoder) to the UI thread.
    loaded = Signal(float)
    load_failed = Signal(str)
    start = Signal()
    finish = Signal()
    cancel = Signal()
    lock = Signal()
    level = Signal(float)
    done = Signal(str, int, int, object)  # text, audio ms, ms until ready, the app it was said in
    error = Signal(str)
    silent = Signal()
    auto_stopped = Signal()
    hotkey_recorded = Signal(object)
    speed_result = Signal(str)
    voice_edit_changed = Signal(bool)
    groq_test_result = Signal(bool, str)
    gemini_test_result = Signal(bool, str)
    refresh_engine = Signal()
    retry_result = Signal(bool, str)
    model_progress = Signal(str, str, int)
    model_download_done = Signal(str, bool, str)
    # For the window.
    status_changed = Signal()
    history_changed = Signal()
    hotkey_changed = Signal(list)
    theme_changed = Signal(str)  # the theme in effect: light or dark
    paused_changed = Signal(bool)
    fix_found = Signal(object)  # a learn.Fix the user made to a dictation (fixes.py)

    def __init__(self, qt: QApplication):
        super().__init__()
        self.qt = qt
        self.settings = settings.load()
        self.hotkey: list[str] = self.settings["hotkey"]
        self.theme_setting: str = self.settings["theme"]
        self.theme = self._resolve_theme()
        qt.setStyleSheet(style.menu_stylesheet(self.theme))
        # With "system", follow Windows when its app theme changes.
        qt.styleHints().colorSchemeChanged.connect(lambda _: self._apply_theme())
        self.status, self.status_text = "loading", "Loading speech model…"
        self.load_secs: float | None = None
        self.last_latency_ms: int | None = None
        self.last_source: str | None = None
        self.downloading_model: str | None = None
        self._reloading_local = False
        self.dictation: dictation.Dictation | None = None
        # Dictations finished while the next one was being recorded: they go in when it stops,
        # not while the hotkey is held. Each is called with quiet=True to leave the bar alone.
        self._backlog: list = []
        self.testing_speed = False
        self.paused = False  # from the tray: the hotkey and the bar don't dictate
        self._told_about_tray = False
        # For a space between dictations: what's before the caret, or else where the last one went.
        self.caret = spacing.CaretReader()
        self._capture_tag = None
        self.refresh_engine.connect(self.sync_engine)
        self._retrying = False
        self.last_insert = spacing.LastInsert()
        # Watches the last dictation for words the user fixes, to learn them (with "learn_fixes").
        self.fixes = fixes.Watcher(self.caret, self.fix_found.emit)
        self._fixes_timer = QTimer(self, interval=500, timeout=self._poll_fixes)

        self.pill = Pill()
        self.pill.start_clicked.connect(self.on_click_start)
        self.pill.cancel_clicked.connect(self.on_click_cancel)
        self.pill.stop_clicked.connect(self.on_click_stop)
        self.pill.show()
        self.sounds = sounds.Sounds()
        # With "save_memory" on, the model is unloaded after a while without dictating.
        self._idle_timer = QTimer(self, singleShot=True, interval=IDLE_UNLOAD_MIN * 60_000,
                                  timeout=self._idle)
        self._fullscreen_timer = QTimer(self, interval=FULLSCREEN_CHECK_MS, timeout=self._check_fullscreen)
        self.apply_settings()

        # Created the first time it's opened: the web view costs ~100 MB, and when Murmur starts
        # with Windows it often never is.
        self.window: MainWindow | None = None
        # Closed for a while, the window is released to free its memory (MainWindow.release).
        self._release_timer = QTimer(self, singleShot=True, interval=RELEASE_WINDOW_MIN * 60_000,
                                     timeout=self._release_window)

        self.tray = QSystemTrayIcon(style.logo_icon(gray=True))
        menu = QMenu()
        menu.addAction("Open Murmur", self.show_window)
        self.status_action = QAction(self.status_text, enabled=False)
        menu.addAction(self.status_action)
        menu.addSeparator()
        self.paste_last_action = menu.addAction("Paste last dictation", self.paste_last)
        self.copy_last_action = menu.addAction("Copy last dictation", self.copy_last)
        self.recent_menu = menu.addMenu("Recent")
        menu.addSeparator()
        self.pause_action = menu.addAction("Pause Murmur", lambda: self.set_paused(not self.paused))
        menu.addAction("Quit Murmur", self.quit)
        menu.aboutToShow.connect(self._fill_menu)
        self.menu = menu
        # The menu takes focus; "Paste last dictation" goes back to the app the user was in.
        self.last_window = inserter.LastAppWindow()
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._tray_clicked)
        self._update_tray()
        self.tray.show()

        self.loaded.connect(self.on_loaded)
        self.load_failed.connect(self.on_load_failed)
        self.start.connect(self.on_start)
        self.finish.connect(self.on_finish)
        self.cancel.connect(self.on_cancel)
        self.lock.connect(self.on_lock)
        self.level.connect(self.pill.set_level)
        self.done.connect(self.on_done)
        self.error.connect(self.on_error)
        self.silent.connect(self.on_silent)
        self.auto_stopped.connect(self.on_click_stop)  # as if ■ was clicked
        self.fix_found.connect(self._learn)
        self.voice_edit_changed.connect(self.pill.set_voice_edit)
        groq_client.default_client.on_quota(lambda _: self.status_changed.emit())

        # Hook callbacks must return fast, so they only post to the UI thread.
        self.keys = hotkey.HoldToTalk(
            on_start=self.start.emit, on_finish=self.finish.emit,
            on_cancel=self.cancel.emit, on_lock=self.lock.emit, hotkey=self.hotkey,
        )
        if not self.keys.start():
            self.pill.show_message("Windows wouldn't let Murmur watch the shortcut. Click the bar to dictate.",
                                   error=True, ms=10000, action="Open log", on_click=self.open_log)
        threading.Thread(target=self.load, daemon=True).start()

    # Loading & engine mode.

    def _dictation_config(self) -> dict:
        if self.settings.get("private_mode") or self.settings["engine_mode"] == "offline":
            return dict(self.settings)
        groq, google = secrets.get_api_keys()
        return {**self.settings, "api_key": groq, "gemini_key": google}

    def _make_dictation(self, rec, kind: str | None, *, hotwords: bool = False) -> dictation.Dictation:
        d = dictation.Dictation(
            rec, on_level=self.level.emit, on_done=self.done.emit, on_error=self.error.emit,
            on_silent=self.silent.emit, on_auto_stop=self.auto_stopped.emit,
            tidy=lambda text: pipeline.process(text, self.settings, language=self.settings.get("language", "en")),
            mic=self.settings["microphone"],
            vocab=vocabulary.Vocabulary(vocabulary.terms(self.settings)),
            get_config=self._dictation_config,
            on_voice_edit=self.voice_edit_changed.emit,
            on_retry_changed=self.status_changed.emit,
            reduce_cpu=self.settings["reduce_cpu"],
        )
        d._rec_kind = kind
        d._rec_hotwords = kind == "parakeet" and hotwords
        return d

    def active_model_label(self, provider: str, offline_label: str) -> str:
        if provider != "offline":
            if provider in ("live", "gemini"):
                name = "Gemini Live 1" if provider == "live" else "Gemini Transcribe 1"
                return name + (" · Smart" if providers.use_smart(self.settings) else " · Verbatim")
            stt = "Turbo" if self.settings.get("cloud_model") == "fast" else "Whisper v3"
            style_name = self.settings.get("cleanup_style", "smart")
            if style_name == "exact":
                return f"Groq {stt} (Exact)"
            return f"Groq {stt} + {style_name.title()} AI (Qwen 3.8 27B)"
        return offline_label

    def load(self):
        t0 = time.perf_counter()
        cfg = self._dictation_config()
        provider = providers.route(cfg)
        if provider != "offline":
            # Instant 0 ms Ready in Hybrid Cloud mode; pre-warm TLS in parallel.
            self.dictation = self._make_dictation(None, None)
            if provider == "groq":
                threading.Thread(target=groq_client.default_client.warm_up,
                                 args=(cfg["api_key"],), daemon=True).start()
            log.info("Ready instantly in Hybrid Cloud mode")
            self.loaded.emit(0.0)
            return
        try:
            kind = engine.resolve_offline_model(self.settings.get("offline_model", "auto"),
                                                self.settings.get("language", "en"))
            has_vocab = bool(vocabulary.terms(self.settings))
            rec = engine.load_warmed(kind, self.settings["reduce_cpu"], has_vocab)
            log.info("Speech model (%s) loaded in %.1f s", kind, time.perf_counter() - t0)
            self.dictation = self._make_dictation(rec, kind, hotwords=has_vocab)
        except Exception as e:
            log.exception("Couldn't load the speech model")
            self.load_failed.emit(str(e))
            return
        self.loaded.emit(time.perf_counter() - t0)

    def sync_engine(self):
        """Reconciles loaded engine state when Mode, API Key, Language, or Offline Model changes."""
        cfg = self._dictation_config()
        provider = providers.route(cfg)
        if provider != "offline":
            if self.dictation is None:
                self.dictation = self._make_dictation(None, None)
            if provider == "groq":
                threading.Thread(target=groq_client.default_client.warm_up,
                                 args=(cfg["api_key"],), daemon=True).start()
            if self.status != "ready":
                self._set_status("ready", "Ready")
                self._update_tray()
                self.pill.ready(self._hint())
            else:
                self.status_changed.emit()
            return
        # Offline mode (or Hybrid without a Groq API key): ensure the chosen local model is ready.
        want = engine.resolve_offline_model(self.settings.get("offline_model", "auto"),
                                            self.settings.get("language", "en"))
        if self.dictation is not None and self.dictation.loaded and self.dictation.loaded_kind == want:
            if self.status != "ready":
                self._set_status("ready", "Ready")
                self._update_tray()
                self.pill.ready(self._hint())
            else:
                self.status_changed.emit()
            return
        if self._reloading_local:
            return
        if self.dictation and self.dictation.busy:
            return
        self._reloading_local = True
        self._set_status("loading", "Loading speech model…")
        self._update_tray()

        def _load_bg():
            t0 = time.perf_counter()
            try:
                if self.dictation is None:
                    self.dictation = self._make_dictation(None, None)
                self.dictation.executor.submit(self.dictation._model, want).result()
                self.loaded.emit(time.perf_counter() - t0)
            except Exception as e:
                log.exception("Couldn't load the offline speech model")
                self.load_failed.emit(str(e))
            finally:
                self._reloading_local = False

        threading.Thread(target=_load_bg, daemon=True).start()

    def _hint(self) -> str:
        if self.paused:
            return "Murmur is paused. Click to resume"
        return f"Click or hold {hotkey.describe(self.hotkey)} to dictate"

    def _set_status(self, status: str, text: str):
        self.status, self.status_text = status, text
        self.status_action.setText(text)
        self.status_changed.emit()

    def on_loaded(self, secs: float):
        self.load_secs = secs if secs > 0 else None
        self._set_status("ready", "Ready")
        self._update_tray()
        self.pill.ready(self._hint())

    def on_load_failed(self, message: str):
        self._set_status("error", "Couldn't load the speech model")
        self._update_tray()
        self.pill.ready(self._hint())
        # The details are in the log; the bar has room for a line.
        self.pill.show_message("Couldn't load the speech model.", error=True, ms=10000,
                               action="Open log", on_click=self.open_log)

    # Dictation (UI thread).

    def _listen(self, hands_free: bool) -> bool:
        if self.paused:
            self.pill.show_message("Murmur is paused.", ms=4000, action="Resume",
                                   on_click=lambda: self.set_paused(False))
            return False
        if self.dictation is None or self._reloading_local:
            self.pill.show_message("Still loading the speech model…", ms=1500)
            return False
        if self.testing_speed or self.dictation.recording:
            return False
        target = inserter.destination()
        app_name = inserter.foreground_app()
        cfg = self._dictation_config()
        cloud = providers.route(cfg) != "offline"
        if not cloud and cfg["language"] in ("hi", "hinglish") and (
                not engine.is_nemotron_installed()
                or (cfg["offline_model"] == "parakeet" and engine.is_model_installed())):
            self.pill.show_message("Hindi needs Nemotron or a cloud key.", error=True, ms=5000)
            return False
        include_text = cloud and cfg["cleanup_style"] != "exact"
        ctx_future = self.caret.start_context(target, include_text) if target else None
        tag = dictation.DictationTag(app=app_name, context_future=ctx_future, target=target)
        if not self.dictation.listen(hands_free, tag=tag, config=cfg):
            return False
        self._capture_tag = tag
        self.fixes.finish()  # its last look at the previous dictation, before this one is pasted
        self.pill.recording(hands_free)
        self.sounds.start()
        if self.settings["save_memory"]:
            self._idle_timer.start()  # counts from the latest dictation
        return True

    def on_start(self):
        self._listen(hands_free=False)

    def on_click_start(self):
        if self.paused:  # the dimmed bar says "Click to resume"
            self.set_paused(False)
            self.pill.show_message("Murmur is on again", ms=1600)
            return
        if self._listen(hands_free=True):
            self.keys.hands_free()

    def on_lock(self):
        # Double tap: now hands-free, so it may finish by itself after a long silence.
        if self.dictation and self.dictation.recording:
            self.dictation.hands_free = True
        self.pill.hands_free()

    def on_finish(self):
        if self.dictation and self.dictation.recording:
            self.dictation.finish()
            self.pill.processing()
            self.sounds.stop()
            if self._backlog:
                # Ones that finished meanwhile go in first. This one's space is then judged from
                # them (LastInsert): the app may not show their paste yet.
                self._flush_backlog(quiet=True)
            elif (self._capture_tag and not self._capture_tag.private and not self._capture_tag.exact
                  and self._capture_tag.target == inserter.destination()):
                # Asks the app what's before the caret (plus UIA field identity) while transcribing.
                self._capture_tag.caret = (self.caret.start_finish(self._capture_tag.target), time.monotonic())
            self._capture_tag = None

    def on_cancel(self):
        self._capture_tag = None
        if self.dictation:
            self.dictation.cancel()
        if self.pill.state in ("record", "handsfree", "process"):
            self.pill.rest()
        self._flush_backlog(quiet=False)

    def _held_back(self, deliver) -> bool:
        """Keeps a finished dictation's outcome (deliver(quiet)) until the one being recorded
        stops. True if it was kept."""
        if self.dictation and self.dictation.recording:
            self._backlog.append(deliver)
            return True
        return False

    def _flush_backlog(self, quiet: bool):
        backlog, self._backlog = self._backlog, []
        for deliver in backlog:
            deliver(quiet)

    def on_click_stop(self):
        self.keys.reset()
        self.on_finish()

    def on_click_cancel(self):
        self.keys.reset()
        self.on_cancel()

    def on_done(self, text: str, audio_ms: int, latency_ms: int, tag):
        if not self._held_back(lambda quiet: self._deliver(text, audio_ms, latency_ms, tag, quiet)):
            self._deliver(text, audio_ms, latency_ms, tag, quiet=False)

    def _deliver(self, text: str, audio_ms: int, latency_ms: int, tag, quiet: bool):
        """Types a finished dictation. `quiet`: the bar shows another one, so it's left alone."""
        if not quiet:
            self.pill.rest()
        self.last_latency_ms = latency_ms
        if isinstance(tag, dictation.DictationTag):
            app = tag.app
            source_label = tag.source_label
            short_source = tag.short_source or None
            replace_selection = tag.replace_selection
        else:
            app = tag
            source_label = ""
            short_source = None
            replace_selection = False
        if source_label:
            self.last_source = source_label
        if text.strip() or "\n" in text:  # just "\n" is "new line" said on its own
            if not isinstance(tag, dictation.DictationTag):
                tag = dictation.DictationTag(app=app, target=inserter.destination())
            how = "held"
            if self.caret.matches(tag, typed_at=self.keys.typed_at):
                how, text = self._insert(text, *tag.caret, quiet=quiet, replace_selection=replace_selection, tag=tag)
            if how == "held":
                # Never redirect an old dictation to the newly focused field or overwrite its clipboard.
                def copy_held():
                    ok = inserter.copy(text, history=False)
                    self.pill.show_message("Copied" if ok else "Clipboard unavailable", error=not ok, ms=2000)
                self.pill.show_message("Text held safely", ms=15000, action="Copy", on_click=copy_held)
            if tag.released:
                self.last_latency_ms = int((time.perf_counter() - tag.released) * 1000)
            log.info("Delivered %d ms audio in %d ms by %s", audio_ms, self.last_latency_ms, how)
            if tag.save_history and not self.settings["private_mode"]:
                history.add(text, audio_ms, app, source=short_source)
                self.history_changed.emit()
        elif audio_ms >= NOTHING_HEARD_MIN_MS and not quiet:
            self.pill.show_message("Didn't catch that", ms=1800)
        self.status_changed.emit()

    def _insert(self, text: str, read, read_started: float, *, tag, quiet=False, replace_selection=False) -> tuple[str, str]:
        """Types text into the focused app, after a space if it would run into what's there, and
        without the capital if it carries on a sentence. When replacing a Voice-Edit selection,
        pastes directly over the selection with no leading space or fix-watching."""
        window = inserter.focus_window()
        if replace_selection or tag.exact or tag.private:
            space = False
        else:
            raw_before = self.caret.result(read, read_started)
            before = raw_before.before if isinstance(raw_before, spacing.CaretSnapshot) else raw_before
            follows = self.last_insert.follows(window, self.keys.typed_at, time.monotonic())
            terms = (self.dictation.vocab.terms if self.dictation and self.dictation.vocab is not None
                     else vocabulary.terms(self.settings))
            text, space = spacing.fit(text, before, follows, self.settings["snippets"], terms)
        how = inserter.paste(text, space_before=space, target=tag.target)
        if how == "held":
            return how, text
        if how == "copy":
            if not quiet:
                self.pill.show_message("Can't type into apps run as administrator. Copied instead.", ms=5000)
        else:
            self.last_insert.record(window, time.monotonic())
            if not quiet:
                self.pill.done()
            if window and tag.learn and not replace_selection and self.settings["learn_fixes"]:
                QTimer.singleShot(250, lambda: self._watch_fixes(text, window[0]))
        return how + (" after a space" if space else ""), text

    # Learning from the user's fixes (fixes.py, learn.py).

    def _watch_fixes(self, text: str, window: int):
        if self.settings["private_mode"]:
            return
        self.fixes.finish()
        self.fixes.start(text, window)
        self._fixes_timer.start()

    def _poll_fixes(self):
        """Reads the watched text again once the user has typed in its window and paused; a last
        time when they've left it or the watch is up."""
        now = time.monotonic()
        focus = inserter.focus_window()
        if (not self.fixes.active or now - self.fixes.started > fixes.WATCH_S
                or not focus or focus[0] != self.fixes.window):
            self.fixes.finish()
            self._fixes_timer.stop()
        elif self.keys.typed_at > self.fixes.read_at and now - self.keys.typed_at >= fixes.IDLE_S:
            self.fixes.check()

    def _learn(self, fix):
        """A word the user fixed by hand: written their way from now on (learn.learning)."""
        if self.settings["private_mode"] or not self.settings["learn_fixes"]:
            return
        change = learn.learning(self.settings, fix)
        if change is None:
            if not fix.strong:
                settings.save(self.settings)  # remember the first occurrence of a real word
            return
        option, value, undo_value = change
        learn.mark(self.settings, fix.write)  # shown as learned on the Words page
        self.set_option(option, value)
        log.info("Learned a fix the user made (%s)", option)

        def undo():
            learn.unmark(self.settings, fix.write)
            learn.reject(self.settings, fix)
            self.set_option(option, undo_value(self.settings[option]))

        if self.pill.state not in ("record", "handsfree", "process"):
            self.pill.show_message(f"Learned “{fix.write}”", ms=6000, action="Undo", on_click=undo)

    def on_error(self, message: str):
        if self._held_back(lambda quiet: self.on_error(message)):
            return
        log.error("%s", message)
        self.keys.reset()
        self.pill.show_message(message, error=True, ms=5000)

    def on_silent(self):
        if self._held_back(lambda quiet: self.on_silent()):
            return
        # Usually Windows' microphone privacy setting, or a muted mic. Clicking opens the setting.
        self.keys.reset()
        self.pill.show_message("Microphone is silent.", error=True, ms=7000, action="Check access",
                               on_click=lambda: os.startfile("ms-settings:privacy-microphone"))

    # Settings.

    def record_hotkey(self):
        self.keys.record(self.hotkey_recorded.emit)

    def cancel_hotkey_recording(self):
        self.keys.stop_recording()

    def set_hotkey(self, names: list[str]):
        self.hotkey = list(names)
        self.settings["hotkey"] = self.hotkey
        settings.save(self.settings)
        self.keys.set_hotkey(self.hotkey)
        self.pill.set_hint(self._hint())
        self._update_tray()
        self.hotkey_changed.emit(self.hotkey)

    def set_option(self, key: str, value) -> bool:
        """A setting from the window (see settings.OPTIONS). Dictation reads them as it goes.
        False if the value isn't valid, and nothing changes."""
        if not settings.valid(key, value):
            log.warning("Ignored an invalid value for the %s setting", key)
            return False
        if key == "private_mode" and (self._retrying or (self.dictation and self.dictation.busy)):
            return False
        self.settings[key] = value
        if key == "private_mode" and value:
            self._fixes_timer.stop()
            self.fixes.finish()
        settings.save(self.settings)
        self.apply_settings(key)
        if key in ("engine_mode", "offline_model", "language", "private_mode", "provider", "cleanup_style"):
            self.sync_engine()
        else:
            self.status_changed.emit()
        return True

    def set_gemini_api_key(self, key: str):
        secrets.set_gemini_api_key(key)
        gemini.default_client.reset()
        self.sync_engine()
        self.status_changed.emit()

    def test_gemini_api_key(self, candidate: str):
        if self.settings["private_mode"]:
            self.gemini_test_result.emit(False, "Private mode is on.")
            return
        key = candidate.strip() if candidate != "__stored__" else secrets.get_gemini_api_key()

        def run():
            self.gemini_test_result.emit(*gemini.default_client.test_connection(key))

        threading.Thread(target=run, daemon=True).start()

    def set_groq_api_key(self, key: str):
        secrets.set_groq_api_key(key)
        groq_client.default_client.clear_cooldowns()
        self.sync_engine()
        self.status_changed.emit()

    def test_groq_api_key(self, candidate: str):
        if self.settings["private_mode"]:
            self.groq_test_result.emit(False, "Private mode is on.")
            return
        key = candidate.strip() if candidate and candidate.strip() != "__stored__" else secrets.get_groq_api_key()

        def run():
            ok, msg = groq_client.default_client.test_connection(key)
            self.groq_test_result.emit(ok, msg)

        threading.Thread(target=run, daemon=True).start()

    def retry_failed(self):
        if self.settings["private_mode"] or self._retrying:
            self.retry_result.emit(False, "Recovery unavailable right now")
            return
        self._retrying = True
        cfg = self._dictation_config()

        def run():
            try:
                offline = self.dictation._local_fallback_transcribe if self.dictation else None
                text, audio_ms, app_name, source = retry_cache.retry(
                    cfg, cfg.get("api_key", ""),
                    transcribe_offline=(lambda a, lang: offline(a, {**cfg, "language": lang})[0]) if offline else None,
                    deliver=lambda text: inserter.copy(text, history=False),
                )
                history.add(text, audio_ms, app_name, source=source)
                self.history_changed.emit()
                self.status_changed.emit()
                self.retry_result.emit(True, "Recovered and copied to clipboard")
            except Exception:
                self.retry_result.emit(False, "Couldn’t recover the recording. Check the engine or clipboard.")
            finally:
                self._retrying = False

        threading.Thread(target=run, daemon=True).start()

    def dismiss_retry(self):
        retry_cache.dismiss()
        self.status_changed.emit()

    def download_model(self, model_key: str):
        if self.downloading_model is not None:
            return
        try:
            spec = model_download.resolve_spec(model_key)
        except ValueError as e:
            self.model_download_done.emit(model_key, False, str(e))
            return
        self.downloading_model = spec.key
        self.status_changed.emit()

        def run():
            try:
                model_download.download_model(
                    spec.key,
                    on_progress=lambda stage, pct: self.model_progress.emit(spec.key, stage, pct),
                )
                self.downloading_model = None
                self.refresh_engine.emit()
                self.status_changed.emit()
                self.model_download_done.emit(spec.key, True, f"{spec.label} is ready")
            except Exception as e:
                log.exception("Couldn't download %s", spec.key)
                self.downloading_model = None
                self.status_changed.emit()
                self.model_download_done.emit(spec.key, False, str(e))

        threading.Thread(target=run, daemon=True).start()

    def apply_settings(self, changed: str | None = None):
        """Hands the settings to the parts that use them: at start and after every change."""
        if self.settings["keep_history"] != history.keep:
            history.keep = self.settings["keep_history"]
            history.prune()
            self.history_changed.emit()
        self.sounds.set_enabled(self.settings["sounds"])
        if self.settings["save_memory"]:
            if not self._idle_timer.isActive():
                self._idle_timer.start()
        else:
            self._idle_timer.stop()
            if changed == "save_memory" and self.dictation:
                self.dictation.preload()  # turned off while unloaded: bring it back now
        self.pill.set_show_idle(self.settings["show_bar"])
        if self.settings["show_bar"]:
            self._fullscreen_timer.start()
        else:
            self._fullscreen_timer.stop()
        if self.dictation:
            self.dictation.reduce_cpu = self.settings["reduce_cpu"]
            if changed in (None, "dictionary", "vocabulary"):
                self.dictation.vocab = vocabulary.Vocabulary(vocabulary.terms(self.settings))
            # Taken from the next dictation on (a stream kept open for the old one is closed then).
            # One that isn't connected falls back to Windows' default until it's back.
            self.dictation.mic = self.settings["microphone"]

    def _resolve_theme(self) -> str:
        return style.system_theme() if self.theme_setting == "system" else self.theme_setting

    def set_theme(self, setting: str):
        if setting not in ("system", "light", "dark"):
            return
        self.theme_setting = setting
        self.settings["theme"] = setting
        settings.save(self.settings)
        self._apply_theme()
        self.status_changed.emit()  # the page shows which option is chosen

    def _apply_theme(self):
        theme = self._resolve_theme()
        if theme == self.theme:
            return
        self.theme = theme
        self.qt.setStyleSheet(style.menu_stylesheet(theme))
        self.theme_changed.emit(theme)

    def run_speed_test(self):
        def run():
            import soundfile as sf
            wav = engine.MODEL_DIR / "test_wavs" / "0.wav"
            if not wav.exists():
                wav = engine.NEMOTRON_DIR / "test_wavs" / "0.wav"
            try:
                if not engine.any_local_model_installed():
                    raise FileNotFoundError("No offline speech model installed yet")
                if not wav.exists():
                    raise FileNotFoundError("Sample recording not found in models/")
                audio, _ = sf.read(wav, dtype="float32")
                lang = self.settings.get("language", "en")
                kind = engine.resolve_offline_model(self.settings.get("offline_model", "auto"), lang)
                t0 = time.perf_counter()
                self.dictation.transcribe(audio, language=lang)
                took = time.perf_counter() - t0
                secs = len(audio) / engine.SAMPLE_RATE
                name = "Nemotron 3.5" if kind == "nemotron" else "Parakeet v2"
                self.speed_result.emit(f"{secs / took:.0f}× faster than real time on {name}: {secs:.1f} s of "
                                       f"speech transcribed in {took * 1000:.0f} ms.")
            except Exception as e:
                self.speed_result.emit(f"The speed test failed: {e}")
            finally:
                self.testing_speed = False

        self.testing_speed = True
        threading.Thread(target=run, daemon=True).start()

    # Window and tray.

    def show_window(self):
        self._release_timer.stop()
        if self.window is None:
            self.window = MainWindow(self)
            # Making the web view holds Python's GIL for up to a second, long enough for Windows
            # to drop the keyboard hook if a key was pressed meanwhile.
            self.keys.rehook()
        self.window.bring_to_front()

    def _release_window(self):
        if self.window is not None and not self.window.isVisible():
            self.window.release()
            self.window = None
            log.info("Released the closed window")

    def _idle(self):
        if not (self.settings["save_memory"] and self.dictation):
            return
        if self.dictation.busy:
            self._idle_timer.start()
        else:
            self.dictation.unload()

    def _check_fullscreen(self):
        """The resting bar hides while a fullscreen window fills its screen."""
        monitor = inserter.fullscreen_monitor()
        self.pill.set_covered(monitor is not None and monitor == inserter.monitor_of(int(self.pill.winId())))

    def _tray_clicked(self, reason):
        if reason == QSystemTrayIcon.Trigger:
            self.show_window()

    def _update_tray(self):
        if self.paused:
            tip = "Murmur: paused"
        elif self.status == "ready":
            tip = f"Murmur: hold {hotkey.describe(self.hotkey)} to dictate"
        else:
            tip = f"Murmur: {self.status_text[0].lower()}{self.status_text[1:]}"
        self.tray.setIcon(style.logo_icon(gray=self.paused or self.status != "ready"))
        self.tray.setToolTip(tip)

    def _fill_menu(self):
        entries = history.load()[:RECENT]
        self.paste_last_action.setEnabled(bool(entries))
        self.copy_last_action.setEnabled(bool(entries))
        self.recent_menu.setEnabled(bool(entries))
        self.recent_menu.clear()
        for entry in entries:
            text = entry.get("text", "")
            label = " ".join(text.split())
            if len(label) > RECENT_CHARS:
                label = label[:RECENT_CHARS - 1].rstrip() + "…"
            self.recent_menu.addAction(label.replace("&", "&&"), lambda text=text: self.copy_text(text))

    def _last_text(self) -> str | None:
        entries = history.load()
        return entries[0].get("text") if entries else None

    def copy_text(self, text: str):
        if inserter.copy(text):
            self.pill.show_message("Copied", ms=1200)

    def copy_last(self):
        if text := self._last_text():
            self.copy_text(text)

    def paste_last(self):
        text = self._last_text()
        if not text:
            return
        # Back to the app the user was in before the tray menu, then paste once it has focus.
        if not self.last_window.activate():
            if inserter.copy(text, history=False):
                self.pill.show_message("Couldn't get back to the app. Copied instead.", ms=3000)
            return
        target = inserter.destination()
        tag = dictation.DictationTag(target=target, private=self.settings["private_mode"], learn=False)

        def insert_last():
            if not target or target != inserter.destination():
                self.pill.show_message("Window changed. Paste cancelled.", ms=3000)
                return
            read = None if tag.private else self.caret.start()
            self._insert(text, read, time.monotonic(), tag=tag)

        QTimer.singleShot(150, insert_last)

    def set_paused(self, paused: bool):
        """Paused, the hotkey and the bar don't dictate (until resumed from the tray)."""
        self.paused = paused
        self.keys.pause(paused)
        if paused and self.dictation and self.dictation.recording:
            self.on_cancel()
        self.pause_action.setText("Resume Murmur" if paused else "Pause Murmur")
        self._update_tray()
        self.pill.set_paused(paused, self._hint())
        log.info("Paused" if paused else "Resumed")
        self.paused_changed.emit(paused)

    def open_log(self):
        os.startfile(logfile.FILE if logfile.FILE.exists() else logfile.FILE.parent)

    def window_closed(self):
        self._release_timer.start()
        if not self._told_about_tray:
            self._told_about_tray = True
            self.tray.showMessage("Murmur is still running",
                                  f"Hold {hotkey.describe(self.hotkey)} to dictate. "
                                  "Click the tray icon to open Murmur.",
                                  QSystemTrayIcon.Information, 4000)

    def quit(self):
        log.info("Murmur quitting")
        # Once asked to quit, nothing may keep Murmur running: a half-quit one has no hotkey and
        # no tray icon, yet holds the single-instance lock, so a new one can't start either.
        threading.Thread(target=_exit_if_stuck, name="murmur-quit", daemon=True).start()
        for step in (self.keys.stop, self._stop_dictation, self.tray.hide):
            try:
                step()
            except Exception:
                log.exception("Couldn't %s while quitting", step.__name__)
        self.qt.quit()

    def _stop_dictation(self):
        if self.dictation:
            self.dictation.cancel()
            self.dictation.close()


# Seconds Murmur may take to quit before it's ended anyway.
QUIT_GRACE_S = 4


def _exit_if_stuck():
    """Ends Murmur if quitting hangs, with every thread's stack in the log to show where."""
    time.sleep(QUIT_GRACE_S)
    stacks = "\n".join(f"Thread {threading._active.get(tid, tid)}:\n{''.join(traceback.format_stack(frame))}"
                       for tid, frame in sys._current_frames().items())
    log.error("Still running %d s after quitting; ending it. Threads:\n%s", QUIT_GRACE_S, stacks)
    logging.shutdown()
    os._exit(1)


def main():
    # Its own taskbar identity, so Windows shows Murmur's icon rather than Python's.
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Murmur.Desktop")
    qt = QApplication(sys.argv)
    qt.setQuitOnLastWindowClosed(False)
    qt.setApplicationName("Murmur")
    qt.setWindowIcon(style.logo_icon())
    style.load_fonts()
    qt.setFont(QFont("Geist", 10))

    # One Murmur at a time: two keyboard hooks would both dictate. The mutex decides, being per
    # Windows session (the pipe's name isn't: another user could hold it). A second launch
    # (Start menu, setup.bat) just brings the running one's window to the front.
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = ctypes.c_void_p
    mutex = kernel32.CreateMutexW(None, False, "Local\\MurmurDictation")  # noqa: F841 (held until exit)
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS: running, or still starting
        probe = QLocalSocket()
        probe.connectToServer(INSTANCE)
        if probe.waitForConnected(500):
            probe.write(b"show")
            probe.waitForBytesWritten(500)
        return

    logfile.setup()
    log.info("Murmur starting (Python %s)", sys.version.split()[0])
    app = App(qt)
    server = QLocalServer()
    server.setSocketOptions(QLocalServer.UserAccessOption)
    QLocalServer.removeServer(INSTANCE)
    server.listen(INSTANCE)
    server.newConnection.connect(lambda: (server.nextPendingConnection(), app.show_window()))

    if "--background" not in sys.argv:
        app.show_window()
    code = qt.exec()
    log.info("Murmur stopped")
    # Straight out: Python's exit would wait for worker threads (decoder, UI Automation, audio),
    # and one stuck in another app's UI Automation would keep Murmur alive. Everything worth
    # keeping (settings, history) is already written.
    logging.shutdown()
    os._exit(code)


if __name__ == "__main__":
    main()
