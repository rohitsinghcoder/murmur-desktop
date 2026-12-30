"""fixes.Watcher's bookkeeping: when a fix is reported, and only once, on a
fake classic Edit control and a reader that runs jobs at once."""
import os

import pytest

from murmur import fixes, learn

WINDOW = 1001
EDIT = 2002
WORDS = {"thanks", "see", "you", "hi", "rohit", "tomorrow", "done", "the", "build", "is", "fixed"}


def is_word(w):
    return w.lower() in WORDS


class App:
    """The focused app: a classic Edit control's text and caret."""

    def __init__(self, text, caret=None):
        self.set(text, caret)

    def set(self, text, caret=None):
        self.text, self.caret = text, len(text) if caret is None else caret

    def read(self, hwnd, whole=False):
        if hwnd != EDIT or whole and len(self.text) > fixes.DOC_CAP:
            return None
        return (self.text if whole else self.text[:self.caret + fixes.AROUND]), self.caret


class Reader:
    """spacing.CaretReader stand-in: runs each job at once, with no UI Automation."""

    def run(self, job):
        job(None, None)


@pytest.fixture
def watch(monkeypatch):
    app = App("")
    found = []
    monkeypatch.setattr(fixes, "_edit_text", app.read)
    monkeypatch.setattr(fixes.inserter, "focus_window", lambda: (WINDOW, EDIT))
    monkeypatch.setattr(fixes.inserter, "window_pid", lambda hwnd: 4242)
    monkeypatch.setattr(fixes.time, "sleep", lambda s: None)
    w = fixes.Watcher(Reader(), found.append)
    w._is_word = is_word  # not Windows' spell checker
    return w, app, found


def pasted(w, app, before, text):
    app.set(before + text)
    w.start(text, WINDOW)


def test_a_fix_counts_once_two_reads_agree(watch):
    w, app, found = watch
    pasted(w, app, "Hi. ", "Thanks, Rohid.")
    app.set("Hi. Thanks, Rohit.")
    w.check()
    assert found == []  # could be a word being retyped
    w.check()
    assert [(f.heard, f.write) for f in found] == [("Rohid", "Rohit")]
    w.check()
    w.finish()
    assert len(found) == 1  # reported once
    assert not w.active


def test_a_word_caught_mid_retype_is_not_reported(watch):
    w, app, found = watch
    pasted(w, app, "", "Thanks, Rohid.")
    app.set("Thanks, Rohi.")
    w.check()
    app.set("Thanks, Rohit.")
    w.check()
    assert found == []  # the two reads disagreed
    w.check()
    assert [(f.heard, f.write) for f in found] == [("Rohid", "Rohit")]


def test_the_last_read_reports_what_it_sees(watch):
    w, app, found = watch
    pasted(w, app, "", "Thanks, Rohid.")
    app.set("Thanks, Rohit. See you tomorrow.")
    w.finish()
    assert [(f.heard, f.write) for f in found] == [("Rohid", "Rohit")]
    w.check()  # the watch is over
    assert len(found) == 1


def test_text_typed_after_the_paste_moves_nothing(watch):
    w, app, found = watch
    pasted(w, app, "Done. ", "The build is fixd.")
    app.set("Done. The build is fixed. See you.")
    w.finish()
    assert [(f.heard, f.write) for f in found] == [("fixd", "fixed")]


def test_murmurs_own_window_is_never_read(watch, monkeypatch):
    w, app, found = watch
    monkeypatch.setattr(fixes.inserter, "window_pid", lambda hwnd: os.getpid())
    reads = []
    monkeypatch.setattr(fixes, "_edit_text", lambda hwnd, whole=False: reads.append(hwnd))
    pasted(w, app, "", "Thanks, Rohid.")
    w.finish()
    assert reads == [] and found == []


def test_nothing_is_watched_once_the_focus_moved_on(watch, monkeypatch):
    w, app, found = watch
    monkeypatch.setattr(fixes.inserter, "focus_window", lambda: (WINDOW + 1, EDIT))
    pasted(w, app, "", "Thanks, Rohid.")
    app.set("Thanks, Rohit.")
    w.finish()
    assert found == [] and w._watch is None


def test_text_that_never_shows_up_is_not_watched(watch):
    w, app, found = watch
    app.set("Something else entirely.")
    w.start("Thanks, Rohid.", WINDOW)
    assert w._watch is None  # tried LANDED_TRIES times, then gave up
    w.finish()
    assert found == []


def test_line_breaks_and_web_spaces_are_normalised():
    assert fixes._nl("a\r\nb\rc d​e﻿") == "a\nb\nc de"


def test_mismatch_says_why_in_lengths_only():
    assert fixes._mismatch("Thanks, Rohid. more", "Thanks, Rohid.") == "it's there, 5 characters before the caret"
    msg = fixes._mismatch("nothing like it", "Thanks, Rohid.")
    assert msg == "read 15 characters before the caret, with 0 of its 2 words"
    assert "Rohid" not in msg


def test_the_spell_checker_falls_back_to_phrases_only(monkeypatch):
    import sys
    import types
    broken = types.ModuleType("murmur.spell")

    class Speller:
        def __init__(self):
            raise OSError("no English spell checker installed")
    broken.Speller = Speller
    monkeypatch.setitem(sys.modules, "murmur.spell", broken)
    w = fixes.Watcher(Reader(), lambda f: None)
    assert w._speller()("Rohid") is True  # every word counts as real: only phrase fixes are strong
    assert isinstance(learn.Fix("a", "b", True, 1.0), learn.Fix)


def test_a_fix_is_found_after_the_caret_went_back_far_before_it(watch):
    w, app, found = watch
    intro = "Some notes from the meeting. " * 30  # longer than AROUND
    pasted(w, app, intro, "Thanks, Rohid.")
    app.set(intro + "Thanks, Rohit.", caret=0)  # fixed, then clicked back at the top
    w.check()
    w.check()
    assert [f.write for f in found] == ["Rohit"]


def test_start_retries_without_blocking_sleep(watch, monkeypatch):
    w, app, found = watch
    scheduled = []

    class FakeTimer:
        daemon = False

        def __init__(self, delay, fn):
            self.delay, self.fn, self.cancelled = delay, fn, False

        def start(self):
            scheduled.append(self)

        def cancel(self):
            self.cancelled = True

    monkeypatch.setattr(fixes.threading, "Timer", FakeTimer)
    monkeypatch.setattr(fixes.time, "sleep", lambda s: (_ for _ in ()).throw(AssertionError("must not sleep")))
    app.set("Not pasted yet.")
    w.start("Thanks, Rohid.", WINDOW)
    assert w._watch is None and len(scheduled) == 1
    # Paste lands before the retry timer fires.
    app.set("Thanks, Rohid.")
    scheduled.pop().fn()
    assert w._watch is not None
    app.set("Thanks, Rohit.")
    w.finish()
    assert [f.write for f in found] == ["Rohit"]
