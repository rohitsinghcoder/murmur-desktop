"""HoldToTalk transitions: dictation started from the bar, reset, pause while
held, a new hotkey while held, F-keys alone, labels."""
import pytest

from murmur import hotkey

RCTRL, ESC, KEY_C, F9 = hotkey.VK_RCONTROL, hotkey.VK_ESCAPE, 0x43, 0x78


@pytest.fixture
def keys(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(hotkey.time, "monotonic", lambda: now[0])
    events = []
    k = hotkey.HoldToTalk(on_start=lambda: events.append("start"), on_finish=lambda: events.append("finish"),
                          on_cancel=lambda: events.append("cancel"), on_lock=lambda: events.append("lock"))
    k.events, k.now = events, now
    return k


def tap(k, vk=RCTRL, secs=0.1):
    k._on_key(vk, True)
    k.now[0] += secs
    k._on_key(vk, False)


def test_started_from_the_bar_one_tap_finishes(keys):
    keys.hands_free()
    tap(keys)
    assert keys.events == ["finish"]


def test_started_from_the_bar_escape_cancels(keys):
    keys.hands_free()
    assert keys._on_key(ESC, True) is True
    assert keys.events == ["cancel"]


def test_typing_while_hands_free_doesnt_cancel(keys):
    tap(keys)
    keys._on_key(RCTRL, True)  # second tap
    keys._on_key(RCTRL, False)
    assert keys.events == ["start", "lock"]
    assert keys._on_key(KEY_C, True) is False
    keys._on_key(KEY_C, False)
    tap(keys)
    assert keys.events == ["start", "lock", "finish"]


def test_reset_mid_hold_makes_the_release_do_nothing(keys):
    keys._on_key(RCTRL, True)
    keys.reset()  # dictation ended some other way (an error, the bar's stop)
    keys.now[0] += 1
    keys._on_key(RCTRL, False)
    assert keys.events == ["start"]


def test_pausing_while_held_ends_quietly_and_passes_keys_through(keys):
    keys._on_key(RCTRL, True)
    keys.pause(True)
    assert keys._on_key(RCTRL, False) is False
    assert keys._on_key(ESC, True) is False
    tap(keys)
    assert keys.events == ["start"]
    keys.pause(False)
    tap(keys, secs=1)
    assert keys.events == ["start", "start", "finish"]


def test_a_new_hotkey_takes_over_at_once(keys):
    keys._on_key(RCTRL, True)
    keys.set_hotkey(["vk_78"])
    keys._on_key(RCTRL, False)
    assert keys._on_key(F9, True) is True  # F9 alone is swallowed: it's the hotkey
    keys.now[0] += 1
    assert keys._on_key(F9, False) is True
    assert keys.events == ["start", "start", "finish"]


def test_a_tap_too_short_to_dictate_cancels_when_the_double_tap_window_ends(keys):
    tap(keys)
    keys._tap_expired()  # the timer firing
    assert keys.events == ["start", "cancel"]
    keys._tap_expired()  # a late duplicate does nothing
    assert keys.events == ["start", "cancel"]


def test_typing_is_timestamped_even_while_paused(keys):
    keys.pause(True)
    keys.now[0] = 123.0
    keys._on_key(KEY_C, True)
    assert keys.typed_at == 123.0


@pytest.mark.parametrize("name, text", [
    ("vk_78", "F9"), ("vk_87", "F24"), ("vk_41", "A"), ("vk_35", "5"), ("vk_63", "Num 3"),
    ("vk_20", "Space"), ("vk_e8", "Key 0xe8"), ("lwin", "Left Win"), ("alt", "Alt"),
])
def test_labels(name, text):
    assert hotkey.label(name) == text


@pytest.mark.parametrize("names", [["vk_78"], ["rctrl"], ["ctrl", "shift", "vk_20"], ["ctrl", "win", "vk_48"], ["vk_14"]])
def test_problem_accepts(names):
    assert hotkey.problem(names) is None


def test_from_pressed_single_modifier_is_sided():
    assert hotkey.from_pressed([0xA5]) == ["ralt"]
    assert hotkey.from_pressed([0x78]) == ["vk_78"]
    assert hotkey.from_pressed([0x20, 0xA1, 0xA2]) == ["ctrl", "shift", "vk_20"]  # modifiers first
