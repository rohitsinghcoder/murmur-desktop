"""Every setting the window may change is checked (settings.OPTIONS), and what Murmur keeps for
itself is checked when read back (settings.INTERNAL)."""
import json

import pytest

from murmur import history, settings

BOOLS = [k for k, v in settings.DEFAULTS.items() if isinstance(v, bool)]


def test_every_option_has_a_default_and_its_default_is_valid():
    for key in settings.OPTIONS:
        assert key in settings.DEFAULTS, key
        assert settings.valid(key, settings.DEFAULTS[key]), key
    for key, check in settings.INTERNAL.items():
        assert check(settings.DEFAULTS[key]), key


@pytest.mark.parametrize("key", [k for k in BOOLS if k in settings.OPTIONS])
@pytest.mark.parametrize("value", [1, 0, "true", None, [True]])
def test_switches_take_only_true_or_false(key, value):
    assert settings.valid(key, True) and settings.valid(key, False)
    assert not settings.valid(key, value)


@pytest.mark.parametrize("value, ok", [
    ("forever", True), ("year", True), ("month", True), ("off", True),
    ("week", False), ("", False), (30, False), (None, False),
])
def test_history_retention_is_one_of_the_choices(value, ok):
    assert settings.valid("keep_history", value) is ok


def test_microphone_is_a_name():
    assert settings.valid("microphone", "")
    assert settings.valid("microphone", "Microphone Array (Realtek(R) Audio)")
    assert not settings.valid("microphone", "x" * 301)
    assert not settings.valid("microphone", 3)


@pytest.mark.parametrize("key", ["dictionary", "snippets"])
def test_pairs(key):
    assert settings.valid(key, [])
    assert settings.valid(key, [["sign off", "Thanks,\nRohit"]])
    assert settings.valid(key, [["a", "x" * 5000]])
    for bad in ([["a", "x" * 5001]], [["   ", "x"]], [["a", "\n"]], [("a", "b")], [["a"]], [["a", 1]],
                "a,b", [["a", "b"]] * 1001, None):
        assert not settings.valid(key, bad), bad


def test_terms():
    assert settings.valid("vocabulary", ["x" * 100])
    for bad in (["x" * 101], [" "], [1], ["ok"] * 1001, None):
        assert not settings.valid("vocabulary", bad)


@pytest.mark.parametrize("key", ["hotkey", "theme", "learned", "learned_words", "nonsense"])
def test_settings_the_window_cant_set(key):
    assert key not in settings.OPTIONS
    assert not settings.valid(key, settings.DEFAULTS.get(key, 1))


@pytest.mark.parametrize("learned, ok", [
    ({"seen": {"a -> b": 2}, "rejected": ["c -> d"]}, True),
    ({"seen": {"a -> b": "2"}, "rejected": []}, False),
    ({"seen": {}, "rejected": [1]}, False),
    ({"seen": [], "rejected": []}, False),
    ({"seen": {}}, False),
    ([], False),
])
def test_learned_memory_is_checked(learned, ok):
    assert settings.INTERNAL["learned"](learned) is ok


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "DIR", tmp_path)
    monkeypatch.setattr(settings, "FILE", tmp_path / "settings.json")
    monkeypatch.setattr(history, "FILE", tmp_path / "history.jsonl")
    return tmp_path


def test_a_damaged_file_gives_the_defaults(folder):
    settings.FILE.write_text('{"digits": fal', encoding="utf-8")
    assert settings.load() == {**settings.DEFAULTS, "onboarded": False}


def test_one_bad_value_doesnt_cost_the_others(folder):
    settings.FILE.write_text(json.dumps({"digits": False, "snippets": [["", "x"]], "sounds": True}),
                             encoding="utf-8")
    s = settings.load()
    assert s["digits"] is False and s["sounds"] is True and s["snippets"] == []


def test_saving_leaves_no_temporary_file(folder):
    settings.save(settings.load())
    assert sorted(p.name for p in folder.iterdir()) == ["settings.json"]
