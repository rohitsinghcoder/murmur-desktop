import pytest

from murmur import hotkey


@pytest.fixture(autouse=True)
def let_go(monkeypatch):
    """What Windows says about held keys (hotkey._held), for tests that feed the hook by hand:
    every key the hook was told is down really is, except those added to this set, which were
    let go where the hook couldn't see (the lock screen, a UAC prompt)."""
    up: set[int] = set()
    monkeypatch.setattr(hotkey, "_held", lambda vk: vk not in up)
    return up
