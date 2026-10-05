import ctypes
import time

import pytest

from murmur import hotkey

RCTRL, ESC, KEY_C = hotkey.VK_RCONTROL, hotkey.VK_ESCAPE, 0x43


@pytest.fixture
def keys(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(hotkey.time, "monotonic", lambda: now[0])
    events = []
    k = hotkey.HoldToTalk(
        on_start=lambda: events.append("start"), on_finish=lambda: events.append("finish"),
        on_cancel=lambda: events.append("cancel"), on_lock=lambda: events.append("lock"),
    )
    k.events, k.now = events, now
    return k


def wait(k, secs):
    k.now[0] += secs


def test_hold_then_release_finishes(keys):
    keys._on_key(RCTRL, True)
    wait(keys, 0.1)
    keys._on_key(RCTRL, True)  # auto-repeat is ignored
    wait(keys, 1.5)
    keys._on_key(RCTRL, False)
    assert keys.events == ["start", "finish"]


def test_single_tap_cancels(keys):
    keys._on_key(RCTRL, True)
    wait(keys, 0.1)
    keys._on_key(RCTRL, False)
    time.sleep(hotkey.DOUBLE_TAP_S + 0.1)  # real timer
    assert keys.events == ["start", "cancel"]


def test_double_tap_locks_then_tap_finishes(keys):
    keys._on_key(RCTRL, True)
    wait(keys, 0.1)
    keys._on_key(RCTRL, False)
    keys._on_key(RCTRL, True)
    keys._on_key(RCTRL, False)
    assert keys.events == ["start", "lock"]
    wait(keys, 5)
    keys._on_key(KEY_C, True)  # typing while hands-free doesn't stop it
    keys._on_key(RCTRL, True)
    assert keys.events == ["start", "lock"]  # finishes on release, not press
    keys._on_key(RCTRL, False)
    assert keys.events == ["start", "lock", "finish"]


def test_shortcut_while_holding_cancels(keys):
    keys._on_key(RCTRL, True)
    assert keys._on_key(KEY_C, True) is False  # the shortcut still reaches the app
    wait(keys, 1)
    keys._on_key(RCTRL, False)
    assert keys.events == ["start", "cancel"]


def test_escape_cancels_and_is_swallowed(keys):
    keys._on_key(RCTRL, True)
    assert keys._on_key(ESC, True) is True
    keys._on_key(RCTRL, False)
    assert keys.events == ["start", "cancel"]


def test_typing_is_noticed_but_the_hotkey_is_not(keys):
    keys._on_key(KEY_C, True)
    keys._on_key(KEY_C, False)
    assert keys.typed_at == 100.0
    wait(keys, 5)
    keys._on_key(RCTRL, True)
    wait(keys, 1)
    keys._on_key(RCTRL, False)
    assert keys.typed_at == 100.0  # dictating doesn't count as typing


def test_paused_hotkey_does_nothing_until_resumed(keys):
    keys.pause(True)
    keys._on_key(RCTRL, True)
    wait(keys, 1)
    keys._on_key(RCTRL, False)
    keys.set_hotkey(["ctrl", "shift", "vk_20"])
    keys.pause(True)
    keys._on_key(CTRL_L, True)
    keys._on_key(SHIFT_L, True)
    assert keys._on_key(SPACE, True) is False  # not swallowed either
    keys._on_key(SPACE, False)
    keys._on_key(SHIFT_L, False)
    keys._on_key(CTRL_L, False)
    assert keys.events == []
    keys.pause(False)
    keys._on_key(CTRL_L, True)
    keys._on_key(SHIFT_L, True)
    keys._on_key(SPACE, True)
    assert keys.events == ["start"]


def test_escape_when_idle_passes_through(keys):
    assert keys._on_key(ESC, True) is False
    assert keys.events == []


CTRL_L, CTRL_R, SHIFT_L, SPACE, WIN_L, F9 = 0xA2, 0xA3, 0xA0, 0x20, 0x5B, 0x78


def test_combo_needs_all_keys_and_swallows_the_trigger_key(keys, monkeypatch):
    keys.set_hotkey(["ctrl", "shift", "vk_20"])
    assert keys._on_key(CTRL_L, True) is False  # modifiers reach the app
    assert keys._on_key(SHIFT_L, True) is False
    assert keys.events == []
    assert keys._on_key(SPACE, True) is True  # Space doesn't type into the app
    assert keys.events == ["start"]
    wait(keys, 1)
    assert keys._on_key(SPACE, False) is True
    assert keys.events == ["start", "finish"]
    keys._on_key(SHIFT_L, False)
    keys._on_key(CTRL_L, False)
    assert keys.events == ["start", "finish"]


def test_space_alone_still_types_with_combo_hotkey(keys):
    keys.set_hotkey(["ctrl", "shift", "vk_20"])
    assert keys._on_key(SPACE, True) is False
    assert keys._on_key(SPACE, False) is False
    assert keys.events == []


def test_generic_modifier_matches_either_side(keys):
    keys.set_hotkey(["ctrl", "vk_20"])
    keys._on_key(CTRL_R, True)
    keys._on_key(SPACE, True)
    assert keys.events == ["start"]


def test_win_combo_presses_dummy_key(keys, monkeypatch):
    tapped = []
    monkeypatch.setattr(hotkey.inserter, "tap", tapped.append)
    keys.set_hotkey(["ctrl", "win"])
    keys._on_key(CTRL_L, True)
    keys._on_key(WIN_L, True)
    assert keys.events == ["start"] and tapped == [hotkey.VK_DUMMY]


def test_recording_captures_combo_and_blocks_keys(keys):
    got = []
    keys.record(got.append)
    assert keys._on_key(CTRL_L, True) is True
    assert keys._on_key(SHIFT_L, True) is True
    assert keys._on_key(SPACE, True) is True
    keys._on_key(SPACE, False)
    keys._on_key(SHIFT_L, False)
    assert got == []
    keys._on_key(CTRL_L, False)
    assert got == [[CTRL_L, SHIFT_L, SPACE]]
    assert keys.events == []  # recording never starts dictation
    assert hotkey.from_pressed(got[0]) == ["ctrl", "shift", "vk_20"]


def test_recording_escape_cancels(keys):
    got = []
    keys.record(got.append)
    keys._on_key(ESC, True)
    assert got == [None]
    keys._on_key(RCTRL, True)
    assert keys.events == ["start"]  # back to normal


@pytest.mark.parametrize("pressed, names, label", [
    ([CTRL_R], ["rctrl"], "Right Ctrl"),
    ([F9], ["vk_78"], "F9"),
    ([CTRL_L, WIN_L], ["ctrl", "win"], "Ctrl + Win"),
    ([SHIFT_L, CTRL_R, SPACE], ["ctrl", "shift", "vk_20"], "Ctrl + Shift + Space"),
])
def test_from_pressed_and_describe(pressed, names, label):
    assert hotkey.from_pressed(pressed) == names
    assert hotkey.describe(names) == label
    assert hotkey.problem(names) is None


@pytest.mark.parametrize("names", [["vk_41"], ["vk_20"], ["shift", "vk_41"], ["vk_1b"], ["ctrl", "vk_1b"],
                                   # common shortcuts: Copy, a browser tab, Windows' lock, Alt+Tab
                                   ["ctrl", "vk_43"], ["ctrl", "vk_31"], ["win", "vk_4c"], ["alt", "vk_09"]])
def test_problem_rejects_typing_keys_and_common_shortcuts(names):
    assert hotkey.problem(names)


@pytest.mark.parametrize("names", [["ctrl", "shift", "vk_43"], ["ctrl", "alt", "vk_4d"], ["alt", "vk_78"]])
def test_less_common_combos_are_fine(names):
    assert hotkey.problem(names) is None


@pytest.mark.parametrize("names, ok", [
    (["rctrl"], True), (["ctrl", "win"], True), (["vk_78"], True), (["ctrl", "shift", "vk_20"], True),
    ("rctrl", False), ([], False), (["f9"], False), (["mouse4"], False), (["vk_zz"], False), ([1], False),
    (["rctrl", "rctrl"], False), (["vk_41"], False),
])
def test_hotkeys_read_from_settings_are_checked(names, ok):
    assert hotkey.valid(names) is ok


# Keys let go where the hook can't see (Win+L, Ctrl+Alt+Del, a UAC prompt): it never gets their
# key-ups. `let_go` (conftest.py) is what Windows says is up meanwhile.

CTRL_L2, ALT_L, SPACE_KEY, WIN = 0xA2, 0xA4, 0x20, 0x5B


def stale(keys, let_go, *vks):
    for vk in vks:
        keys._on_key(vk, True)  # seen going down...
        let_go.add(vk)  # ...but let go unseen


def test_a_combo_isnt_completed_by_keys_let_go_unseen(keys, let_go):
    keys.set_hotkey(["ctrl", "alt", "vk_20"])
    stale(keys, let_go, CTRL_L2, ALT_L)  # Ctrl+Alt+Del
    keys.events.clear()
    assert keys._on_key(SPACE_KEY, True) is False  # typed, not swallowed
    keys._on_key(SPACE_KEY, False)
    assert keys.events == []


def test_ctrl_win_isnt_started_by_ctrl_alone_after_win_l(keys, let_go):
    keys.set_hotkey(["ctrl", "win"])
    stale(keys, let_go, WIN)
    keys.events.clear()
    keys._on_key(CTRL_L2, True)
    assert keys.events == []


def test_recording_a_hotkey_forgets_keys_let_go_unseen(keys, let_go):
    stale(keys, let_go, ALT_L)
    got = []
    keys.record(got.append)
    keys._on_key(0x78, True)
    keys._on_key(0x78, False)
    assert got == [[0x78]]


def test_a_hotkey_let_go_unseen_is_released_by_the_watch(keys, let_go):
    keys._on_key(RCTRL, True)
    wait(keys, 2)
    keys._check_held()
    assert keys.events == ["start"]  # still held
    let_go.add(RCTRL)
    keys._check_held()
    assert keys.events == ["start", "finish"]
    let_go.discard(RCTRL)
    keys._on_key(RCTRL, True)  # and the next press starts afresh
    assert keys.events == ["start", "finish", "start"]


def test_the_watch_leaves_a_hotkey_it_cant_ask_about(keys, let_go):
    keys.set_hotkey(["vk_78"])  # F9 alone is swallowed: Windows never sees it down
    keys._on_key(0x78, True)
    let_go.add(0x78)
    keys._check_held()
    assert keys.events == ["start"]


def test_an_exception_in_the_hook_lets_the_key_through(keys, monkeypatch):
    def boom(vk, down):
        raise RuntimeError("bug")
    monkeypatch.setattr(keys, "_on_key", boom)
    passed = []
    monkeypatch.setattr(hotkey.user32, "CallNextHookEx", lambda *a: passed.append(a) or 0)
    kb = hotkey.KBDLLHOOKSTRUCT(vkCode=0x41)
    assert keys._hook(0, hotkey.WM_KEYDOWN, ctypes.addressof(kb)) == 0
    assert passed
