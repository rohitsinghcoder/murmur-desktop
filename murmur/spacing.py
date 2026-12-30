"""Whether a dictation needs a space in front of it, so two in a row don't run together
("Hello there.How are you?"). Like the Android app, which adds one when the character before
the cursor isn't whitespace.

The characters before the caret are read with Windows UI Automation. Apps can be slow to answer,
or hang, so that happens on a thread of its own with a strict time limit. When it can't tell, a
dictation right after the last one into the same window, with no typing in between, gets a space.
"""
import ctypes
import logging
import math
import os
import sys
import time
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from ctypes import wintypes
from dataclasses import dataclass

from . import casing, inserter

log = logging.getLogger(__name__)

user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowLongW.restype = ctypes.c_long
user32.SendMessageTimeoutW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
                                       wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_size_t)]
user32.SendMessageTimeoutW.restype = wintypes.LPARAM
WM_GETTEXT, WM_GETTEXTLENGTH, EM_GETSEL = 0x0D, 0x0E, 0xB0
SMTO_ABORTIFHUNG = 0x2
GWL_STYLE, ES_PASSWORD = -16, 0x0020
CONTEXT_BEFORE_CHARS = 120
MAX_SELECTION_CHARS = 2000


@dataclass(frozen=True)
class CaretContext:
    """Text immediately before the cursor and any highlighted selection (never from passwords)."""
    before_cursor: str | None = None
    selected_text: str | None = None
    blocked: bool = False
    field: tuple | None = None


@dataclass(frozen=True)
class CaretSnapshot:
    """Parallel release-time snapshot: 2 chars before caret + UIA field identity."""
    before: str | None = None
    field: tuple | None = None
    blocked: bool = False
    target: tuple | None = None

# No space after these: the dictation continues what they open.
OPENERS = "([{<“‘«¿¡/@#$—-"
# Dictated text starting with these attaches to what comes before it.
ATTACHES = ".,;:!?)]}>”’»%…"
QUOTES = "\"'"
# How long the fallback trusts that the caret is still right after the last dictation.
FOLLOW_S = 120.0
# The longest a dictation waits for the app to say what's before the caret.
READ_TIMEOUT_S = 0.15


def needs_space(text: str, before: str | None, follows_last=False) -> bool:
    """`before`: the (up to two) characters before the caret, "" at the start of a field, or None
    if unknown. `follows_last`: the last dictation went into the same place moments ago."""
    if not text or text[0].isspace() or text[0] in ATTACHES:
        return False
    if before is None:
        return follows_last
    if not before:
        return False
    c = before[-1]
    if c.isspace() or c in OPENERS:
        return False
    if c in QUOTES:
        # A straight quote after a word closes it ("said "hi"|"); anywhere else it opens one.
        prev = before[:-1]
        return bool(prev) and not prev.isspace() and prev not in OPENERS
    return True


def fit(text: str, before: str | None, follows_last: bool, snippets=(), terms=()) -> tuple[str, bool]:
    """A dictation made to fit where it goes: without its capital if it carries on a sentence
    (casing.continue_sentence; not a snippet, which is typed as written, nor the user's own
    words), and whether it needs a space in front (needs_space). Returns (text, space)."""
    if text not in {out for _, out in snippets}:
        text = casing.continue_sentence(text, before, keep=terms)
    return text, needs_space(text, before, follows_last)


class LastInsert:
    """Where and when the last dictation went, for when the app can't say what's before the caret."""

    def __init__(self):
        self.window = None
        self.at = -math.inf

    def record(self, window, now: float):
        self.window, self.at = window, now

    def follows(self, window, typed_at: float, now: float) -> bool:
        """Whether the caret is most likely still right after the last dictation: same window,
        not long ago, and no key typed since (which could have moved it)."""
        return (window is not None and window == self.window and now - self.at < FOLLOW_S
                and typed_at < self.at)


class CaretReader:
    """Reads the characters before the caret in the focused app, on its own thread."""

    def __init__(self):
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="murmur-uia")
        self._pending: Future | None = None
        self._uia = None
        # Loads UI Automation now: the first time, comtypes also generates its wrappers (slow).
        self._executor.submit(self._load)

    def start(self) -> Future | None:
        """Starts a read. None if an earlier one is still stuck in some app."""
        if self._pending is not None and not self._pending.done():
            return None
        self._pending = self._executor.submit(self._read)
        return self._pending

    def start_finish(self, target=None) -> Future | None:
        """Parallel release-time read capturing both before-caret chars and UIA field identity."""
        if self._pending is not None and not self._pending.done():
            return None
        self._pending = self._executor.submit(self._read_finish, target)
        return self._pending

    def start_context(self, target=None, include_text=True) -> Future | None:
        """Reads up to 120 chars before cursor + highlighted selection (for Cloud AI & Voice-Edit).
        Returns None if an earlier UIA read is still stuck."""
        if self._pending is not None and not self._pending.done():
            return None
        self._pending = self._executor.submit(self._read_context, target, include_text)
        return self._pending

    def run(self, job) -> Future:
        """Runs job(uia, mod) on this thread, after any read before it (fixes.py reads there too).
        `uia` is None if UI Automation is unavailable."""
        return self._executor.submit(lambda: job(self._uia, getattr(self, "_mod", None)))

    @staticmethod
    def result(read: Future | None, started: float) -> str | None:
        """The read's result, waiting until READ_TIMEOUT_S after it started, or None."""
        if read is None:
            return None
        try:
            return read.result(timeout=max(0.0, started + READ_TIMEOUT_S - time.monotonic()))
        except FutureTimeout:
            log.info("The app took too long to say what's before the caret")
            return None
        except Exception:
            log.warning("Couldn't read what's before the caret", exc_info=True)
            return None

    def _load(self):
        try:
            # UI Automation clients should live in the multithreaded apartment. comtypes joins
            # one when first imported, and this is the thread that imports it.
            sys.coinit_flags = 0  # COINIT_MULTITHREADED
            import comtypes.client
            self._mod = comtypes.client.GetModule("UIAutomationCore.dll")
            self._uia = comtypes.client.CreateObject(self._mod.CUIAutomation, interface=self._mod.IUIAutomation)
        except Exception:
            log.warning("UI Automation is unavailable; spacing falls back to a guess", exc_info=True)

    def _read(self) -> str | None:
        if inserter.foreground_pid() == os.getpid():
            # Murmur's own window would have to answer on the UI thread, which is waiting.
            return None
        focus = inserter.focus_window()
        before = edit_before_caret(focus[1]) if focus else None
        if before is None and self._uia is not None:
            element = self._uia.GetFocusedElement()
            if element and not element.CurrentIsPassword:
                before = before_caret(self._uia, self._mod, element)
        return before

    def _read_finish(self, target=None) -> CaretSnapshot:
        if target and target != inserter.destination():
            return CaretSnapshot(blocked=True, target=target)
        if inserter.foreground_pid() == os.getpid():
            return CaretSnapshot(target=target)
        focus = inserter.focus_window()
        before = edit_before_caret(focus[1]) if focus else None
        field = None
        if before is None and self._uia is not None:
            element = self._uia.GetFocusedElement()
            if element:
                try:
                    if element.CurrentIsPassword:
                        return CaretSnapshot(blocked=True, target=target)
                except Exception:
                    return CaretSnapshot(blocked=True, target=target)
                try:
                    field = tuple(element.GetRuntimeId())
                except Exception:
                    field = None
                before = before_caret(self._uia, self._mod, element)
        if target and target != inserter.destination():
            return CaretSnapshot(blocked=True, target=target)
        return CaretSnapshot(before=before, field=field, blocked=False, target=target)

    def _read_context(self, target=None, include_text=True) -> CaretContext:
        if target and target != inserter.destination():
            return CaretContext(blocked=True)
        if inserter.foreground_pid() == os.getpid():
            return CaretContext()
        focus = inserter.focus_window()
        ctx = edit_context(focus[1]) if focus and include_text else None
        if ctx is None and self._uia is not None:
            element = self._uia.GetFocusedElement()
            if element:
                try:
                    if element.CurrentIsPassword:
                        return CaretContext(blocked=True)
                except Exception:
                    return CaretContext(blocked=True)
                try:
                    field = tuple(element.GetRuntimeId())
                except Exception:
                    field = None
                data = uia_context(self._uia, self._mod, element, check_password=False) if include_text else None
                data = data or CaretContext()
                ctx = CaretContext(data.before_cursor, data.selected_text, data.blocked, field)
        if target and target != inserter.destination():
            return CaretContext(blocked=True)
        return ctx or CaretContext()

    def matches(self, tag, typed_at: float = 0.0):
        if tag.target is None or inserter.destination() != tag.target:
            return False
        original = self.result(tag.context_future, time.monotonic())
        if tag.context_future and original is None and not tag.context_future.done():
            return False
        if original and original.blocked:
            return False
        if original and original.selected_text and not tag.replace_selection:
            return False
        if tag.replace_selection or (original and original.field):
            if not tag.replace_selection:
                caret_fut, caret_started = getattr(tag, "caret", (None, 0.0))
                if caret_fut is not None and typed_at < caret_started:
                    snap = self.result(caret_fut, caret_started)
                    if isinstance(snap, CaretSnapshot) and snap.target == tag.target:
                        return bool(not snap.blocked and original and snap.field == original.field)
            # Wait briefly for any earlier UIA read (e.g. on_finish snapshot) so start_context
            # never fails spuriously because self._pending is still finishing.
            started = time.monotonic()
            pending = getattr(self, "_pending", None)
            if pending is not None and not pending.done():
                try:
                    pending.result(timeout=max(0.0, started + READ_TIMEOUT_S - time.monotonic()))
                except Exception:
                    pass
            current = self.result(self.start_context(tag.target, tag.replace_selection), started)
            if not current or current.blocked or not original or current.field != original.field:
                return False
            if tag.replace_selection and current.selected_text != tag.selected_text:
                return False
        return True


def uia_context(uia, mod, element, before_count=CONTEXT_BEFORE_CHARS, max_sel=MAX_SELECTION_CHARS,
                *, check_password=True) -> CaretContext | None:
    """Reads up to `before_count` chars before the caret/selection and any highlighted selection
    from a UI Automation element. Returns empty context for password fields."""
    if element is None:
        return None
    if check_password:
        try:
            if element.CurrentIsPassword:
                return CaretContext(blocked=True)
        except Exception:
            return CaretContext(blocked=True)
    pattern = element.GetCurrentPattern(mod.UIA_TextPatternId)
    if not pattern:
        return None
    rng = None
    selected: str | None = None
    selection = pattern.QueryInterface(mod.IUIAutomationTextPattern).GetSelection()
    if selection and selection.Length:
        rng = selection.GetElement(0)
        try:
            raw_sel = rng.GetText(max_sel + 1)
            if raw_sel and len(raw_sel) > max_sel:
                return CaretContext(blocked=True)
            if raw_sel and raw_sel.strip():
                selected = raw_sel
        except Exception:
            return CaretContext(blocked=True)
    else:
        pattern2 = element.GetCurrentPattern(mod.UIA_TextPattern2Id)
        if pattern2:
            _, rng = pattern2.QueryInterface(mod.IUIAutomationTextPattern2).GetCaretRange()
    if not rng:
        return CaretContext(selected_text=selected)
    before: str | None = None
    try:
        r = rng.Clone()
        r.MoveEndpointByRange(mod.TextPatternRangeEndpoint_End, r, mod.TextPatternRangeEndpoint_Start)
        r.MoveEndpointByUnit(mod.TextPatternRangeEndpoint_Start, mod.TextUnit_Character, -before_count)
        raw_before = r.GetText(before_count + 1)[-before_count:]
        before = raw_before if raw_before and raw_before.strip() else None
    except Exception:
        before = None
    return CaretContext(before_cursor=before, selected_text=selected)


def edit_context(hwnd, before_count=CONTEXT_BEFORE_CHARS, max_sel=MAX_SELECTION_CHARS) -> CaretContext | None:
    """Reads before-cursor context and highlighted selection from a classic Win32 Edit control."""
    name = ctypes.create_unicode_buffer(32)
    if not hwnd or not user32.GetClassNameW(hwnd, name, 32) or name.value.lower() != "edit":
        return None
    if user32.GetWindowLongW(hwnd, GWL_STYLE) & ES_PASSWORD:
        return CaretContext(blocked=True)

    def send(msg, wparam=0, lparam=0) -> int | None:
        result = ctypes.c_size_t()
        if not user32.SendMessageTimeoutW(hwnd, msg, wparam, lparam, SMTO_ABORTIFHUNG, 100, ctypes.byref(result)):
            return None
        return result.value

    length, sel = send(WM_GETTEXTLENGTH), send(EM_GETSEL)
    if length is None or sel is None or length > 0xFFFF:
        return None
    lo, hi = sel & 0xFFFF, (sel >> 16) & 0xFFFF
    start, end = min(lo, hi), max(lo, hi)
    if end - start > max_sel:
        return CaretContext(blocked=True)
    read_len = min(length, max(start, end))
    buf = ctypes.create_unicode_buffer(read_len + 1)
    if read_len and not send(WM_GETTEXT, read_len + 1, ctypes.addressof(buf)):
        return None
    text = buf.value
    raw_before = text[max(0, start - before_count):start]
    before = raw_before if raw_before and raw_before.strip() else None
    selected = None
    if end > start:
        raw_sel = text[start:end]
        if raw_sel.strip() and len(raw_sel) <= max_sel:
            selected = raw_sel
    return CaretContext(before_cursor=before, selected_text=selected)


def before_caret(uia, mod, element, count=2) -> str | None:
    """Up to `count` characters before the caret (or the selection, which the text will replace)
    in a UI Automation element; "" at the start of the field; None if it doesn't say."""
    pattern = element.GetCurrentPattern(mod.UIA_TextPatternId)
    if not pattern:
        return None
    rng = None
    selection = pattern.QueryInterface(mod.IUIAutomationTextPattern).GetSelection()
    if selection and selection.Length:
        rng = selection.GetElement(0)
    else:
        # Some apps only report the caret itself (it's at the end of a selection, so second best).
        pattern2 = element.GetCurrentPattern(mod.UIA_TextPattern2Id)
        if pattern2:
            _, rng = pattern2.QueryInterface(mod.IUIAutomationTextPattern2).GetCaretRange()
    if not rng:
        return None
    rng = rng.Clone()
    # Collapse to the start of the caret or selection, then reach back.
    rng.MoveEndpointByRange(mod.TextPatternRangeEndpoint_End, rng, mod.TextPatternRangeEndpoint_Start)
    rng.MoveEndpointByUnit(mod.TextPatternRangeEndpoint_Start, mod.TextUnit_Character, -count)
    return rng.GetText(count + 1)[-count:]


def edit_before_caret(hwnd, count=2) -> str | None:
    """The same for classic Win32 Edit controls, which UI Automation shows without a text pattern."""
    name = ctypes.create_unicode_buffer(32)
    if not hwnd or not user32.GetClassNameW(hwnd, name, 32) or name.value.lower() != "edit":
        return None
    if user32.GetWindowLongW(hwnd, GWL_STYLE) & ES_PASSWORD:
        return None

    def send(msg, wparam=0, lparam=0) -> int | None:
        result = ctypes.c_size_t()
        if not user32.SendMessageTimeoutW(hwnd, msg, wparam, lparam, SMTO_ABORTIFHUNG, 100, ctypes.byref(result)):
            return None
        return result.value

    # Across processes EM_GETSEL can't fill pointers, but it returns both ends packed in 16 bits.
    length, sel = send(WM_GETTEXTLENGTH), send(EM_GETSEL)
    if length is None or sel is None or length > 0xFFFF:
        return None
    start = sel & 0xFFFF
    buf = ctypes.create_unicode_buffer(start + 1)
    if start and not send(WM_GETTEXT, start + 1, ctypes.addressof(buf)):
        return None
    return buf.value[max(0, start - count):start]
