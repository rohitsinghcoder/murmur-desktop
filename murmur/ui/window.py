"""Murmur's window: the HTML interface in ui/web, shown in a Qt WebEngine (Chromium) view.

The page talks to Murmur through `Bridge` over QWebChannel.
"""
import json
import logging
import os
import threading
from ctypes import wintypes
from pathlib import Path

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QColor, QDesktopServices, QGuiApplication
from PySide6.QtWebChannel import QWebChannel
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import QFileDialog, QVBoxLayout, QWidget

from .. import engine, history, learn, logfile, mics, settings, startup
from .. import hotkey as hk
from . import frame, style

WEB = Path(__file__).resolve().parent / "web"
VERSION = "0.3.0"
REPO = "https://github.com/rohitsinghcoder/murmur-desktop"
# Pages the window may open in the browser, by name (Bridge.openLink).
LINKS = {
    "repo": REPO,
    "releases": f"{REPO}/releases",
    "android": "https://github.com/rohitsinghcoder/Murmur",
}
DEFAULT_HOTKEY = settings.DEFAULTS["hotkey"]
# A dictation's history update waits until the bar's check mark has played (pill.TICK_MS):
# reading a long history back takes the UI thread a while.
HISTORY_DELAY_MS = 900
log = logging.getLogger("murmur.window")


class Bridge(QObject):
    """What the page can ask of Murmur, and what Murmur tells the page."""

    stateChanged = Signal()
    historyChanged = Signal()
    hotkeyRecorded = Signal(str)
    speedResult = Signal(str)
    startupChanged = Signal(str)  # an error message, or "" when it worked
    micLevel = Signal(float)  # 0..1, while the mic check on Home runs
    pageThemed = Signal()  # the page is halfway into a new theme; MainWindow's frame follows
    maximizedChanged = Signal(bool)  # for the page's maximise/restore button
    windowAction = Signal(str)  # the page's window buttons: minimize, maximize, close

    def __init__(self, app):
        super().__init__()
        self.app = app
        self._history_timer = QTimer(self, singleShot=True, interval=HISTORY_DELAY_MS,
                                     timeout=self.historyChanged.emit)
        # Kept, so detach() can undo them when the window is released (see MainWindow.release).
        self._links = [
            (app.status_changed, self.stateChanged),
            (app.hotkey_changed, lambda _: self.stateChanged.emit()),
            (app.history_changed, self._history_later),
            (app.hotkey_recorded, self._recorded),
            (app.speed_result, self.speedResult),
            (app.theme_changed, lambda _: self.stateChanged.emit()),
            (app.paused_changed, lambda _: self.stateChanged.emit()),
        ]
        for signal, slot in self._links:
            signal.connect(slot)
        self.monitor = mics.Monitor(self.micLevel.emit)

    def detach(self):
        """Stops listening to Murmur: the window is going away."""
        for signal, slot in self._links:
            signal.disconnect(slot)
        self._links = []
        self._history_timer.stop()
        self.monitor.stop()

    def _history_later(self):
        """History changed (a dictation): the page reads it again shortly, if it's on screen.
        Hidden, it reads it when shown (MainWindow.bring_to_front)."""
        if self.app.window is not None and self.app.window.isVisible():
            self._history_timer.start()

    @Slot(result=str)
    def state(self) -> str:
        a = self.app
        return json.dumps({
            "hotkey": [hk.label(k) for k in a.hotkey],
            "hotkeyText": hk.describe(a.hotkey),
            "isDefaultHotkey": a.hotkey == DEFAULT_HOTKEY,
            "status": a.status,
            "statusText": a.status_text,
            "version": VERSION,
            "model": engine.MODEL_LABEL,
            "loadSecs": a.load_secs,
            "lastLatencyMs": a.last_latency_ms,
            "dataDir": str(history.DIR),
            "logFile": str(logfile.FILE),
            "paused": a.paused,
            "theme": a.theme_setting,
            "resolvedTheme": a.theme,
            "startup": startup.enabled(),
            "options": {k: a.settings[k] for k in settings.OPTIONS},
            "learnedWords": learn.marked(a.settings),
        })

    @Slot(result=str)
    def history(self) -> str:
        entries = history.load()
        return json.dumps({"entries": entries, "stats": history.stats(entries)}, ensure_ascii=False)

    @Slot(str)
    def copy(self, text: str):
        QGuiApplication.clipboard().setText(text)

    @Slot(float)
    def deleteEntry(self, entry_time: float):
        history.delete(int(entry_time))
        self.historyChanged.emit()

    @Slot()
    def clearHistory(self):
        history.clear()
        self.historyChanged.emit()

    @Slot(result=str)
    def exportHistory(self) -> str:
        """Asks where to save, then writes the history there. Returns what to tell the user."""
        start = Path.home() / "Documents" / "Murmur history.md"
        path, _ = QFileDialog.getSaveFileName(self.app.window, "Export history", str(start),
                                              "Markdown (*.md);;Text (*.txt)")
        if not path:
            return ""
        try:
            n = history.export(Path(path))
        except OSError as e:
            return f"Couldn't export: {e.strerror or e}"
        return f"Exported {n:,} {'dictation' if n == 1 else 'dictations'}"

    @Slot()
    def recordHotkey(self):
        self.app.record_hotkey()

    @Slot()
    def cancelHotkey(self):
        self.app.cancel_hotkey_recording()

    @Slot()
    def resetHotkey(self):
        self.app.set_hotkey(DEFAULT_HOTKEY)

    @Slot(str)
    def setTheme(self, setting: str):
        self.app.set_theme(setting)

    @Slot()
    def themeShown(self):
        self.pageThemed.emit()

    @Slot(str)
    def window(self, action: str):
        self.windowAction.emit(action)

    @Slot(str, str, result=bool)
    def setOption(self, key: str, value: str) -> bool:
        """Changes a setting; the value comes as JSON. False if it wasn't valid (not saved)."""
        return self.app.set_option(key, json.loads(value))

    @Slot(bool, result=str)
    def microphones(self, refresh: bool) -> str:
        """The microphones to choose from. With `refresh`, looking again for ones plugged in since
        the last time: only when the list is opened, and only while nothing is recording, as that
        restarts the audio system (and closes the mic kept open between dictations)."""
        a = self.app
        if refresh and not (a.dictation and a.dictation.busy) and not self.monitor.running:
            try:
                if a.dictation:
                    a.dictation.close()  # the stream kept open between dictations
                mics.refresh()
                if a.dictation:
                    a.dictation.device = mics.find(a.settings["microphone"])
            except Exception:
                log.warning("Couldn't look for microphones", exc_info=True)
        names = [d["name"] for d in mics.inputs()]
        return json.dumps({"default": mics.default_name(), "devices": names}, ensure_ascii=False)

    @Slot(result=bool)
    def startMicCheck(self) -> bool:
        """Starts the level meter for the first-run mic check. False if the mic won't open."""
        return self.monitor.start(mics.find(self.app.settings["microphone"]))

    @Slot()
    def stopMicCheck(self):
        self.monitor.stop()

    @Slot(bool)
    def setStartup(self, on: bool):
        # PowerShell makes the shortcut, which takes a moment: not on the UI thread.
        def run():
            try:
                startup.set_enabled(on)
                self.startupChanged.emit("")
            except Exception as e:
                self.startupChanged.emit(str(e) or "failed")

        threading.Thread(target=run, daemon=True).start()

    @Slot()
    def speedTest(self):
        self.app.run_speed_test()

    @Slot()
    def openDataFolder(self):
        history.DIR.mkdir(parents=True, exist_ok=True)
        os.startfile(history.DIR)

    @Slot()
    def openLog(self):
        if logfile.FILE.exists():
            os.startfile(logfile.FILE)
        else:
            self.openDataFolder()

    @Slot(bool)
    def setPaused(self, paused: bool):
        self.app.set_paused(paused)

    @Slot(str)
    def openLink(self, name: str):
        if name in LINKS:
            QDesktopServices.openUrl(QUrl(LINKS[name]))

    def _recorded(self, vks):
        if not vks:
            self.hotkeyRecorded.emit(json.dumps({"cancelled": True}))
            return
        names = hk.from_pressed(vks)
        reason = hk.problem(names)
        if reason:
            self.hotkeyRecorded.emit(json.dumps({"error": f"{hk.describe(names)}: {reason}"}))
            return
        self.app.set_hotkey(names)
        self.hotkeyRecorded.emit(json.dumps({"ok": True, "hotkeyText": hk.describe(names)}))


class _Page(QWebEnginePage):
    """The page `murmur` (the Bridge) is exposed to: it only ever shows Murmur's own page. Links
    open in the browser by name (Bridge.openLink), never in here."""

    def acceptNavigationRequest(self, url, nav_type, is_main_frame) -> bool:
        return url.isLocalFile() and Path(url.toLocalFile()).resolve() == WEB / "index.html"

    def createWindow(self, window_type):
        return None


class MainWindow(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app = app
        self.setWindowTitle("Murmur")
        self.setWindowIcon(style.logo_icon())
        self.resize(1080, 720)
        self.setMinimumSize(880, 600)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.view = QWebEngineView(self)
        # Off the record: no cache or cookies written to disk. Created after the view, so the
        # page (owned by the view) is destroyed before its profile.
        self.profile = QWebEngineProfile(self)
        page = _Page(self.profile, self.view)
        self.view.setPage(page)
        # Chromium's menu, for Cut, Copy and Paste in text fields: the page turns it off
        # everywhere else (app.js, "contextmenu").
        self.view.setContextMenuPolicy(Qt.DefaultContextMenu)
        self.bridge = Bridge(app)
        self.channel = QWebChannel(page)
        self.channel.registerObject("murmur", self.bridge)
        page.setWebChannel(self.channel)
        # The theme rides in the URL so the first frame is already in it (no flash).
        url = QUrl.fromLocalFile(str(WEB / "index.html"))
        url.setQuery(f"theme={app.theme}")
        # The page draws the title bar itself (see frame.py), so a theme switch changes the whole
        # window at once. The page crossfades and says when it's halfway (Bridge.themeShown);
        # the frame's own bits (the border's dark mode, the fill behind the page) follow then.
        # The timer covers a page that can't say.
        self._frame_timer = QTimer(self, singleShot=True, interval=1000, timeout=self._apply_frame)
        self._on_theme = lambda _: self._frame_timer.start()
        app.theme_changed.connect(self._on_theme)
        self.bridge.pageThemed.connect(self._apply_frame)
        self.bridge.windowAction.connect(self._window_action)
        self._apply_frame()
        page.load(url)
        lay.addWidget(self.view)

    def _apply_frame(self):
        """The window frame and the fill behind the page, in the current theme."""
        self._frame_timer.stop()
        theme = self.app.theme
        self.setStyleSheet(f"background: {style.BG[theme]};")
        self.view.page().setBackgroundColor(QColor(style.BG[theme]))
        if self.isVisible():
            style.title_bar(self, theme)

    def nativeEvent(self, event_type, message):
        if event_type == b"windows_generic_MSG":
            result = frame.handle(wintypes.MSG.from_address(int(message)), self.devicePixelRatioF())
            if result is not None:
                return True, result
        return super().nativeEvent(event_type, message)

    def showEvent(self, event):
        super().showEvent(event)
        frame.refresh(int(self.winId()))

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.WindowStateChange:
            self.bridge.maximizedChanged.emit(self.isMaximized())

    def _window_action(self, action: str):
        if action == "minimize":
            self.showMinimized()
        elif action == "maximize":
            self.showNormal() if self.isMaximized() else self.showMaximized()
        elif action == "close":
            self.close()

    def bring_to_front(self):
        if self.isMinimized():
            self.showNormal()
        self.show()
        style.title_bar(self, self.app.theme)
        self.raise_()
        self.activateWindow()
        self.bridge.historyChanged.emit()

    def release(self):
        """Frees the window (its web view is ~130 MB) once it's been closed a while; Murmur makes
        a new one when it's opened again."""
        self.app.theme_changed.disconnect(self._on_theme)
        self.bridge.detach()
        self.deleteLater()

    def closeEvent(self, event):
        # Closing the window keeps Murmur running in the tray, like Wispr Flow.
        event.ignore()
        self.bridge.monitor.stop()
        self.app.cancel_hotkey_recording()
        self.bridge.hotkeyRecorded.emit(json.dumps({"cancelled": True}))
        self.hide()
        self.app.window_closed()
