"""Exercise the actual WebChannel and page, without a microphone, tray, network or user files."""
import copy
import os
import re
import subprocess
import sys
import time
from pathlib import Path


def test_pyside6_webengine_pin_matches_qt_version():
    """PySide6 6.12+ split QtWebEngine out of PySide6-Addons into PySide6-WebEngine."""
    reqs = (Path(__file__).resolve().parents[1] / "requirements.txt").read_text("utf-8")
    pins = dict(re.findall(r"^(PySide6-[A-Za-z0-9_-]+)==([^\s#]+)", reqs, re.M))
    essentials = pins["PySide6-Essentials"]
    assert pins.get("PySide6-Addons") == essentials
    major_minor = tuple(int(p) for p in essentials.split(".")[:2])
    if major_minor >= (6, 12):
        webengine = pins.get("PySide6-WebEngine", "")
        assert webengine.startswith(essentials + "."), (
            f"PySide6-WebEngine ({webengine!r}) must match PySide6-Essentials ({essentials!r})"
        )


def test_window():
    # WebEngine must be imported before QApplication is constructed. Run in isolation
    # from tests which already have a Qt application (e.g. test_pill).
    root = Path(__file__).resolve().parents[1]
    result = subprocess.run([sys.executable, str(Path(__file__).resolve())], cwd=root, timeout=45)
    assert result.returncode == 0


def smoke_test():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from qtpy.QtCore import QObject, QEvent
    from qtpy.QtTest import QTest
    from qtpy.QtWidgets import QApplication

    from murmur import history, mics, retry_cache, secrets, settings, startup
    from murmur.__main__ import App, MainWindow

    class TestApp(App):
        def __init__(self):
            QObject.__init__(self)
            self.settings = dict(copy.deepcopy(settings.DEFAULTS), onboarded=True, engine_mode="offline")
            self.hotkey = self.settings["hotkey"]
            self.status, self.status_text = "ready", "Ready"
            self.theme = self.theme_setting = "light"
            self.paused = False
            self.last_latency_ms = self.load_secs = self.downloading_model = self.last_source = None

        def set_option(self, key, value):
            if not settings.valid(key, value):
                return False
            self.settings[key] = value
            self.status_changed.emit()
            return True

        def set_theme(self, setting):
            self.theme = self.theme_setting = setting
            self.theme_changed.emit(setting)

        def set_paused(self, paused):
            self.paused = paused
            self.paused_changed.emit(paused)

    now = int(time.time() * 1000)
    history.load = lambda: [
        dict(time=now, text="One example", app="chrome.exe", audioMs=1300),
        dict(time=now - 4000, text="Another entry", app="code.exe", audioMs=1400),
    ]
    startup.enabled = lambda: False
    secrets.get_api_keys = lambda: ("", "test")
    retry_cache.pending_audio_ms = lambda: None
    mics.inputs = lambda: []
    mics.default_name = lambda: None

    qt = QApplication([])
    app = TestApp()
    win = app.window = MainWindow(app)
    win.resize(880, 600)
    win.show()
    page = win.view.page()

    def run(js):
        response = []
        page.runJavaScript(js, 0, response.append)
        deadline = time.monotonic() + 5
        while not response:
            assert time.monotonic() < deadline, js
            QTest.qWait(10)
        return response[0]

    def wait_for(condition):
        deadline = time.monotonic() + 10
        while not run(condition):
            assert time.monotonic() < deadline, condition
            QTest.qWait(30)

    wait_for("document.querySelectorAll('.entry').length === 2")
    updates = []
    win.bridge.stateChanged.connect(lambda: updates.append("state"))
    win.bridge.historyChanged.connect(lambda: updates.append("history"))
    for hide in (win.hide, win.showMinimized):
        hide()
        updates.clear()
        for _ in range(3):
            app.status_changed.emit()
            app.history_changed.emit()
        assert not updates and not win.bridge._history_timer.isActive()
        win.bring_to_front()
        assert updates == ["state", "history"]
    run("$('.themes [data-value=dark]').click()")
    wait_for("document.documentElement.dataset.theme === 'dark'")
    assert app.theme == "dark"
    run("$('[data-status-toggle]').click()")
    wait_for("!$('[data-resume]').hidden")
    assert app.paused
    run("$('[data-resume]').click()")
    wait_for("!$('[data-practice]').hidden")
    run("$('[data-practice]').click()")
    assert run("document.activeElement === $('[data-try]')")
    run("$('[data-practice-close]').click(); $('[data-search]').value = 'example'; "
        "$('[data-search]').dispatchEvent(new Event('input'))")
    wait_for("$$('.entry').length === 1 && $('mark').textContent === 'example'")
    run("$('[data-nav=words]').click(); $('[data-word]').value = 'Murmur'; "
        "$('[data-word-form]').requestSubmit()")
    wait_for("$('.word-text')?.textContent === 'Murmur'")
    run("$('[data-nav=snippets]').click(); $('[data-from]').value = 'sign off'; "
        "$('[data-to]').value = 'Thanks'; $('[data-pair-form]').requestSubmit()")
    wait_for("$('.pair-to')?.textContent === 'Thanks'")
    run("$('[data-engine-chip]').click()")
    assert run("!$('[data-category=engine]').hidden && $('.page.active').dataset.page === 'settings'")
    run("$('[data-radios=engine_mode] [data-value=hybrid]').click()")
    wait_for("!$('[data-radios=provider]').closest('.row').hidden")
    run("$('[data-radios=provider] [data-value=live]').click()")
    wait_for("$('[data-hero-mode]').textContent.includes('Gemini Live')")
    run("$('[data-gemini-toggle]').click()")
    assert run("!$('[data-gemini-panel]').hidden && !$('[data-gemini-input]').value")
    run("$('[data-option=private_mode]').click()")
    wait_for("$('[data-gemini-panel]').hidden && $('[data-hero-mode]').textContent.includes('Private')")
    run("$('[data-option=private_mode]').click()")
    wait_for("$('[data-hero-mode]').textContent.includes('Gemini Live')")
    for category in ("engine", "text", "general", "appearance"):
        run(f"$('.categories [data-value={category}]').click()")
        assert run("$('main').scrollWidth === $('main').clientWidth"), category
        if category == "general":
            run("const cpu = $('[data-option=reduce_cpu]'); cpu.focus(); cpu.click()")
            wait_for("state.options.reduce_cpu && document.activeElement.getAttribute('aria-checked') === 'true'")
            assert app.settings["reduce_cpu"]
    run("$('[data-nav=about]').click()")
    assert run("$('.page.active').dataset.page === 'about'")
    assert app.settings["vocabulary"] == ["Murmur"]
    assert app.settings["snippets"] == [["sign off", "Thanks"]]
    win.release()
    # Destroy the page before Python tears down the WebEngine profile.
    qt.sendPostedEvents(None, QEvent.DeferredDelete)


if __name__ == "__main__":
    os.environ.update(QT_QPA_PLATFORM="offscreen", QTWEBENGINE_CHROMIUM_FLAGS="--disable-gpu")
    smoke_test()
