"""The bar's states, messages and animation, on Qt's offscreen platform (nothing is shown). Also a
guard against PySide6 API changes: no other test builds a Qt widget."""
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6.QtCore import QEvent, QPointF, Qt  # noqa: E402
from PySide6.QtGui import QMouseEvent  # noqa: E402

from murmur import pill  # noqa: E402


@pytest.fixture(scope="module")
def qt():
    return QtWidgets.QApplication.instance() or QtWidgets.QApplication([])


@pytest.fixture
def bar(qt, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(pill.time, "perf_counter", lambda: now[0])
    p = pill.Pill()
    p.setAttribute(Qt.WA_DontShowOnScreen)

    def run(secs):
        for _ in range(int(secs * 60)):
            now[0] += 1 / 60
            p._tick()
    p.run = run
    yield p
    p.timer.stop()
    p.deleteLater()


def size(p):
    return round(p.w.value), round(p.h.value)


def test_a_dictation_goes_through_the_states(bar):
    bar.ready("Click or hold Right Ctrl to dictate")
    assert bar.state == "rest" and not bar.loading
    bar.recording()
    bar.run(1)
    assert bar.state == "record" and size(bar) == pill.SIZES["record"]
    bar.hands_free()
    bar.processing()
    bar.run(1)
    assert bar.state == "process" and size(bar) == pill.SIZES["process"]
    bar.done()
    bar._end_message()  # the check mark's timer
    bar.run(1)
    assert bar.state == "rest" and size(bar) == pill.SIZES["rest"]
    assert not bar.timer.isActive()  # settled at rest: no more frames


def test_processing_only_follows_recording(bar):
    bar.ready("hint")
    bar.processing()
    assert bar.state == "rest"


def test_static_hover_and_messages_sleep_and_wake_on_input(bar):
    bar.ready("Click to dictate")
    bar.enterEvent(None)
    bar.run(1)
    assert bar.hover and not bar.timer.isActive()
    bar.leaveEvent(None)
    assert bar.timer.isActive()
    bar.show_message("Copied", ms=5000)
    bar.run(1)
    assert not bar.timer.isActive() and bar._message_timer.isActive()
    bar._end_message()
    assert bar.state == "rest" and bar.timer.isActive()


def test_a_long_message_is_cut_short_to_fit_with_its_action(bar):
    done = []
    bar.show_message("x" * 500, action="Undo", on_click=lambda: done.append(1))
    text, text_w, action_w = bar._message_layout()
    assert text.endswith("…") and action_w > 0
    assert text_w + action_w + pill.ACTION_GAP + pill.MESSAGE_PAD <= pill.WIN_W
    bar.run(1)
    centre = bar._pill_rect().center()
    bar.mousePressEvent(QMouseEvent(QEvent.MouseButtonPress, centre, centre, Qt.LeftButton, Qt.LeftButton,
                                    Qt.NoModifier))
    assert done == [1] and bar.state == "rest"


def test_an_action_needs_a_click_handler(bar):
    bar.show_message("Copied", action="Undo")
    assert bar.action_label == "" and bar._message_layout()[2] == 0


def test_the_resting_bar_steps_aside_but_the_pill_never_does(bar):
    bar.ready("hint")
    bar.set_covered(True)
    assert not bar.idle_shown
    bar.recording()
    assert bar.isVisible()  # in use, it shows even over a fullscreen video
    bar.set_show_idle(False)
    bar.set_covered(False)
    assert not bar.idle_shown


def test_clicking_the_resting_bar_starts_hands_free_once_loaded(bar):
    clicks = []
    bar.start_clicked.connect(lambda: clicks.append(1))
    at = QPointF(pill.WIN_W / 2, pill.WIN_H - 10)
    press = QMouseEvent(QEvent.MouseButtonPress, at, at, Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
    bar.mousePressEvent(press)
    assert clicks == []  # still loading
    bar.ready("hint")
    bar.mousePressEvent(press)
    assert clicks == [1]
