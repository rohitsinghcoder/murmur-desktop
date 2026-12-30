"""inserter.paste's decisions, the Unicode typing and the fullscreen test, on a fake clipboard and
fake windows: nothing touches the real clipboard, keyboard or screen."""

import pytest

from murmur import inserter

USER = [(inserter.CF_UNICODETEXT, "what the user copied"), (0xC123, b"rich text")]


class Clipboard:
    """Stands in for the Windows clipboard as inserter's helpers see it."""

    def __init__(self, contents):
        self.contents, self.seq = list(contents), 1
        self.discarded = []

    def write(self, text, temporary=True):
        self.contents, self.seq = [(inserter.CF_UNICODETEXT, text)], self.seq + 1
        return True

    def restore(self, saved, only_if=None):
        if only_if is not None and self.seq != only_if:
            self.discarded.append(saved)
            return False
        self.contents, self.seq = list(saved), self.seq + 1
        return True


class Timers:
    """threading.Timer stand-in: the restore runs when the test says."""

    def __init__(self):
        self.pending = []

    def __call__(self, secs, fn, args=()):
        timers = self

        class T:
            daemon = False

            def start(self):
                timers.pending.append(self)

            def cancel(self):
                timers.pending.remove(self)

            def run(self):
                fn(*args)
        return T()

    def fire(self):
        self.pending.pop(0).run()


@pytest.fixture
def env(monkeypatch):
    clip, timers, sent, typed = Clipboard(USER), Timers(), [], []
    monkeypatch.setattr(inserter, "foreground_elevated", lambda: False)
    monkeypatch.setattr(inserter, "_snapshot", lambda: list(clip.contents))
    monkeypatch.setattr(inserter, "_write_clipboard", clip.write)
    monkeypatch.setattr(inserter, "_restore", clip.restore)
    monkeypatch.setattr(inserter, "_discard", clip.discarded.append)
    monkeypatch.setattr(inserter, "_wait_readable", lambda timeout=0.5: True)
    monkeypatch.setattr(inserter, "_wait_modifiers_up", lambda timeout=0: None)
    monkeypatch.setattr(inserter, "_pending", None)
    monkeypatch.setattr(inserter, "_send", sent.append)
    monkeypatch.setattr(inserter, "type_keys", typed.append)
    monkeypatch.setattr(inserter.user32, "GetClipboardSequenceNumber", lambda: clip.seq)
    monkeypatch.setattr(inserter.threading, "Timer", timers)
    return clip, timers, sent, typed


def test_paste_sends_ctrl_v_then_puts_the_clipboard_back(env):
    clip, timers, sent, typed = env
    assert inserter.paste("Hello there.") == "paste"
    assert clip.contents == [(inserter.CF_UNICODETEXT, "Hello there.")]
    keys = [(i.u.ki.wVk, i.u.ki.dwFlags) for i in sent[0]]
    up = inserter.KEYEVENTF_KEYUP
    assert keys == [(inserter.VK_CONTROL, 0), (inserter.VK_V, 0), (inserter.VK_V, up), (inserter.VK_CONTROL, up)]
    timers.fire()
    assert clip.contents == USER and not typed


def test_space_before_goes_into_the_pasted_text(env):
    clip, timers, sent, typed = env
    inserter.paste("How are you?", space_before=True)
    assert clip.contents == [(inserter.CF_UNICODETEXT, " How are you?")]


def test_something_copied_meanwhile_is_left_on_the_clipboard(env):
    clip, timers, sent, typed = env
    inserter.paste("Hello.")
    clip.contents, clip.seq = [(inserter.CF_UNICODETEXT, "copied after")], clip.seq + 1
    timers.fire()
    assert clip.contents == [(inserter.CF_UNICODETEXT, "copied after")]
    assert clip.discarded == [USER]  # the snapshot's metafile handles are freed


def test_an_app_run_as_administrator_gets_the_text_on_the_clipboard(env, monkeypatch):
    clip, timers, sent, typed = env
    monkeypatch.setattr(inserter, "foreground_elevated", lambda: True)
    assert inserter.paste("Hello.", space_before=True) == "copy"
    assert clip.contents == [(inserter.CF_UNICODETEXT, "Hello.")]  # no space: pasted by hand
    assert not sent and not timers.pending


def test_a_clipboard_that_cant_be_read_falls_back_to_typing(env, monkeypatch):
    clip, timers, sent, typed = env
    monkeypatch.setattr(inserter, "_snapshot", lambda: None)
    assert inserter.paste("Hello.", space_before=True) == "type"
    assert typed == [" Hello."] and clip.contents == USER and not timers.pending


def test_a_failed_write_puts_the_clipboard_back_and_types(env, monkeypatch):
    clip, timers, sent, typed = env
    restored = []
    monkeypatch.setattr(inserter, "_write_clipboard", lambda text, temporary=True: False)
    monkeypatch.setattr(inserter, "_restore", lambda saved, only_if=None: restored.append(saved))
    assert inserter.paste("Hello.") == "type"
    assert restored == [USER] and typed == ["Hello."]


# A paste within RESTORE_AFTER_S of the last one used to snapshot the last dictation (still on
# the clipboard) as "what the user had", and the user's clipboard was lost.
def test_two_pastes_close_together_still_give_back_the_users_clipboard(env):
    clip, timers, sent, typed = env
    inserter.paste("One.")
    inserter.paste("Two.")  # before the first restore ran: it takes that one over
    assert len(timers.pending) == 1
    timers.fire()
    assert clip.contents == USER


def test_a_restore_leaves_what_was_copied_while_it_waited_for_the_clipboard(monkeypatch):
    # The real _restore, on a fake Windows clipboard: something was copied (sequence 6) after
    # our text (5) while opening the clipboard waited on another app.
    calls, discarded = [], []
    monkeypatch.setattr(inserter, "_open_clipboard", lambda: True)
    monkeypatch.setattr(inserter.user32, "GetClipboardSequenceNumber", lambda: 6)
    monkeypatch.setattr(inserter.user32, "EmptyClipboard", lambda: calls.append("empty"))
    monkeypatch.setattr(inserter.user32, "CloseClipboard", lambda: calls.append("close"))
    monkeypatch.setattr(inserter, "_discard", discarded.append)
    assert inserter._restore(USER, only_if=5) is False
    assert calls == ["close"] and discarded == [USER]


def test_ctrl_v_carries_scan_codes(env):
    clip, timers, sent, typed = env
    inserter.paste("Hi.")
    scans = [i.u.ki.wScan for i in sent[0]]
    assert scans == [0x1D, 0x2F, 0x2F, 0x1D]  # Ctrl and V on a standard keyboard


def test_typing_sends_utf16_units_as_unicode_key_presses(monkeypatch):
    sent = []
    monkeypatch.setattr(inserter, "_send", sent.extend)
    inserter.type_keys("a₹\U0001F600")  # a, rupee sign, an emoji (a surrogate pair)
    units = [(i.u.ki.wScan, i.u.ki.dwFlags) for i in sent]
    down, up = inserter.KEYEVENTF_UNICODE, inserter.KEYEVENTF_UNICODE | inserter.KEYEVENTF_KEYUP
    assert units == [(0x61, down), (0x61, up), (0x20B9, down), (0x20B9, up),
                     (0xD83D, down), (0xD83D, up), (0xDE00, down), (0xDE00, up)]


def test_swap_clipboard_opens_clipboard_once(monkeypatch):
    calls = []
    monkeypatch.setattr(inserter, "_open_clipboard", lambda timeout=1.0: calls.append("open") or True)
    monkeypatch.setattr(inserter, "_snapshot_open", lambda: calls.append("snap") or USER)
    monkeypatch.setattr(inserter, "_write_open", lambda text, temporary=True: calls.append(("write", text)) or True)
    monkeypatch.setattr(inserter.user32, "CloseClipboard", lambda: calls.append("close") or True)
    prev, ok = inserter._swap_clipboard("Hello.")
    assert prev == USER and ok is True
    assert calls == ["open", "snap", ("write", "Hello."), "close"]


# ---- Fullscreen windows (the resting bar steps aside) ------------------------------------------

SCREEN = (0, 0, 1920, 1080)


@pytest.fixture
def window(monkeypatch):
    """A fake window on a 1920x1080 monitor: set its rect, maximised flag and caption."""
    w = {"rect": SCREEN, "zoomed": False, "caption": False}

    def get_rect(hwnd, ref):
        r = ref._obj
        r.left, r.top, r.right, r.bottom = w["rect"]
        return True

    def get_info(monitor, ref):
        ref._obj.rcMonitor.left, ref._obj.rcMonitor.top, ref._obj.rcMonitor.right, ref._obj.rcMonitor.bottom = SCREEN
        return True

    monkeypatch.setattr(inserter.user32, "GetWindowLongW",
                        lambda hwnd, idx: inserter.WS_CAPTION if w["caption"] else 0)
    monkeypatch.setattr(inserter.user32, "IsZoomed", lambda hwnd: w["zoomed"])
    monkeypatch.setattr(inserter.user32, "MonitorFromWindow", lambda hwnd, flags: 7)
    monkeypatch.setattr(inserter.user32, "GetWindowRect", get_rect)
    monkeypatch.setattr(inserter.user32, "GetMonitorInfoW", get_info)
    return w


def test_a_window_covering_the_screen_without_a_title_bar_is_fullscreen(window):
    assert inserter.filled_monitor(1) == 7


def test_chromes_fullscreen_is_maximised_and_a_pixel_short(window):
    window.update(zoomed=True, rect=(0, 0, 1920, 1079))  # an auto-hidden taskbar's edge left free
    assert inserter.filled_monitor(1) == 7


def test_a_maximised_window_with_a_title_bar_is_not_fullscreen(window):
    window.update(zoomed=True, caption=True, rect=(-8, -8, 1928, 1088))
    assert inserter.filled_monitor(1) is None


def test_a_window_short_of_the_screen_is_not_fullscreen(window):
    window.update(rect=(0, 0, 1920, 1040))  # stops at the taskbar
    assert inserter.filled_monitor(1) is None
    assert inserter.filled_monitor(0) is None
