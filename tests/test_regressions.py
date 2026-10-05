"""Bugs found in review (October 2026), each fixed: these keep them fixed."""
import json
import math

import pytest

from murmur import dictation, pipeline, replace, settings


# 1. replace._key strips spaces before turning hyphens into spaces, so a phrase with a hyphen at
#    either end ("-", "pre-", "e-", "I -") gets a key with a stray space ("", "pre ", "e ", "i "),
#    while the regex built from `p.split()` matches the bare word, whose key has no space:
#    table[_key(m.group(0))] raises KeyError. Dictation._run turns that into "Dictation failed: ''"
#    on EVERY dictation (for "-", whose pattern matches the empty string everywhere), until the
#    entry is removed. settings._pairs / _terms accept all of these, and so does the Words page
#    (app.js phraseKey has the same trim-then-replace order).
#    Fix (replace.py:23):  return _SEPARATOR.sub(" ", phrase.lower()).strip()
@pytest.mark.parametrize("key, value, text", [
    ("dictionary", [["-", "—"]], "Any dictation at all."),  # every dictation fails
    ("dictionary", [["e-", "E-"]], "Send an e mail."),
    ("dictionary", [["I -", "x"]], "I think so."),
    ("vocabulary", ["pre-"], "It is a pre order."),  # vocabulary terms are mapped to themselves
    ("snippets", [["sig-", "Thanks, Rohit"]], "Add my sig please."),
])
def test_phrases_with_a_hyphen_at_either_end_never_break_dictation(key, value, text):
    assert settings.valid(key, value)
    s = {**settings.DEFAULTS, key: value}
    pipeline.process(text, s)  # once a KeyError


def test_a_separator_only_phrase_is_ignored():
    assert replace.dictionary("Fast - and cheap.", [["-", "—"]]) == "Fast - and cheap."
    assert replace.snippets("Fast - and cheap.", [["- -", "x"]]) == "Fast - and cheap."


# 2. dictation.join only drops a mark heard on both sides of a cut when it's the SAME mark. The two
#    pieces are decoded separately, so one can hear a comma and the other a full stop at the cut:
#    "observed Phebe,. Turning away." reaches the user (cleanup's ",+[.]" fix only runs when the
#    text has a filler in it). Suggested: when the text so far ends with any mark in PUNCTUATION
#    and the next piece starts with one, keep only one (the right-hand one decided the capital
#    that follows it).
@pytest.mark.parametrize("pieces", [
    [" observed Phebe,", ". Turning away."],
    [" It is done.", ", and then some."],
])
def test_join_never_leaves_two_marks_at_a_cut(pieces):
    text = dictation.join(pieces)
    assert not any(a in dictation.PUNCTUATION and b in dictation.PUNCTUATION
                   for a, b in zip(text, text[1:])), text


# 3. pill.Spring is integrated with semi-implicit Euler (stiffness 420, damping 30), stable only
#    for dt < 0.0495 s; Pill._tick clamps dt to 0.05 (pill.py:276). At a sustained ~20 fps (a
#    busy or throttled UI thread) every step multiplies the error by -1.034: the bar oscillates
#    with growing size instead of settling. Pill._tick now clamps dt to MAX_STEP_S.
def test_bar_spring_settles_at_the_largest_step_the_bar_takes():
    pytest.importorskip("PySide6")
    from murmur.pill import MAX_STEP_S, Spring
    s = Spring(8.0)
    s.target = 34.0  # rest -> record height
    for _ in range(300):  # 10 s at the slowest frame rate Pill._tick steps by
        s.step(MAX_STEP_S)
    assert math.isfinite(s.value) and s.settled


# 4. settings.load only catches OSError/ValueError. A settings.json that is valid JSON but not an
#    object (null, [], "x": e.g. hand-edited, or written by a future version) raises
#    AttributeError at data.setdefault, and Murmur doesn't start (App.__init__ -> settings.load()).
@pytest.mark.parametrize("content", ["null", "[]", '"x"', "5"])
def test_settings_file_that_is_not_an_object_falls_back_to_defaults(tmp_path, monkeypatch, content):
    from murmur import history
    monkeypatch.setattr(settings, "DIR", tmp_path)
    monkeypatch.setattr(settings, "FILE", tmp_path / "settings.json")
    monkeypatch.setattr(history, "FILE", tmp_path / "history.jsonl")
    settings.FILE.write_text(content, encoding="utf-8")
    assert settings.load()["hotkey"] == ["rctrl"]


# 5. "hotkey" and "theme" are in DEFAULTS but neither in OPTIONS nor INTERNAL, so load() takes
#    whatever the file says. A bad theme ("auto") makes App.__init__ raise KeyError in
#    style.menu_stylesheet / style.BG; a bad hotkey ("f9" as a string, or ["mouse4"]) makes
#    hotkey.key_vks raise ValueError in HoldToTalk.set_hotkey. Either way Murmur doesn't start.
#    Fix: INTERNAL["theme"] = lambda v: v in ("system", "light", "dark") and
#    INTERNAL["hotkey"] = a check that every name is in hotkey.SIDED/GENERIC or "vk_" + hex.
@pytest.mark.parametrize("key, value", [("theme", "auto"), ("hotkey", "f9"), ("hotkey", ["mouse4"]),
                                        ("hotkey", [])])
def test_settings_drop_a_theme_or_hotkey_murmur_cant_use(tmp_path, monkeypatch, key, value):
    from murmur import history
    monkeypatch.setattr(settings, "DIR", tmp_path)
    monkeypatch.setattr(settings, "FILE", tmp_path / "settings.json")
    monkeypatch.setattr(history, "FILE", tmp_path / "history.jsonl")
    settings.FILE.write_text(json.dumps({key: value}), encoding="utf-8")
    assert settings.load()[key] == settings.DEFAULTS[key]
