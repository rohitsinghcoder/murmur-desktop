"""Dictation history as JSON lines in %USERPROFILE%\\.murmur, private to this Windows user.

Not in AppData: Microsoft Store Python silently redirects AppData writes into its sandbox, where
other apps (like Notepad for "Open history") can't find them.
"""
import json
import os
import threading
import time
from datetime import date, timedelta
from functools import wraps
from pathlib import Path

DIR = Path.home() / ".murmur"
FILE = DIR / "history.jsonl"
_OLD_FILE = Path(os.environ.get("APPDATA", Path.home())) / "Murmur" / "history.jsonl"
# What inserter.foreground_app() calls Murmur's own window. Dictations into its try-it box are
# practice: they're not saved, and older ones already saved are left out of history and stats.
TRY_IT = "Murmur"
# An average typist, for "faster than typing" and the time saved.
TYPING_WPM = 40
# How long dictations are kept (the "keep_history" setting), in days; None is forever. "off"
# saves nothing new but leaves what's there until it's cleared.
KEEP = {"forever": None, "year": 365, "month": 30, "off": 0}
keep = "forever"  # set by the app from its settings


_migrated_for: tuple[str, str] | None = None


def _migrate():
    global _migrated_for
    pair = (str(FILE), str(_OLD_FILE))
    if _migrated_for == pair:
        return
    if _OLD_FILE.exists() and not FILE.exists():
        DIR.mkdir(parents=True, exist_ok=True)
        _OLD_FILE.replace(FILE)
        try:
            _OLD_FILE.parent.rmdir()
        except OSError:
            pass
    _migrated_for = pair


_last_time = 0
# Recovery runs on a worker while the UI can append, prune, or delete. Keep the
# file and its in-memory snapshot in step across each read/modify/write.
_lock = threading.RLock()
_cache: tuple[tuple, list[dict]] = ((), [])


def _locked(fn):
    @wraps(fn)
    def run(*args, **kwargs):
        with _lock:
            return fn(*args, **kwargs)
    return run


def _file_key() -> tuple:
    stat = FILE.stat()
    return str(FILE), stat.st_ino, stat.st_mtime_ns, stat.st_size


@_locked
def add(text: str, audio_ms: int, app: str | None, source: str | None = None):
    if app == TRY_IT or keep == "off" or not text.strip():
        return
    _migrate()
    DIR.mkdir(parents=True, exist_ok=True)
    # The time is also the entry's id (delete, undo), so it must be unique: two dictations saved
    # within the same millisecond would otherwise be deleted together.
    global _last_time, _cache
    _last_time = max(int(time.time() * 1000), _last_time + 1)
    entry = {"time": _last_time, "text": text, "audioMs": audio_ms, "app": app}
    if source:
        entry["source"] = source
    line = (json.dumps(entry, ensure_ascii=False) + "\n").encode("utf-8")
    with FILE.open("a+b") as f:
        cached = bool(_cache[0]) and _cache[0] == _file_key()
        # A line cut short (power lost mid-write) is skipped by load(); this one mustn't join it.
        if f.seek(0, os.SEEK_END):
            f.seek(-1, os.SEEK_END)
            if f.read(1) != b"\n":
                line = b"\n" + line
        f.write(line)
    if cached:
        # Only extend the snapshot we actually appended to. An external edit
        # or a retention rewrite invalidates it on the next load.
        key = _file_key()
        if key[1] == _cache[0][1] and key[3] == _cache[0][3] + len(line):
            _cache[1].insert(0, entry)
            _cache = (key, _cache[1])
        else:
            _cache = ((), [])
    else:
        _cache = ((), [])
    prune()


def _write(entries: list[dict]):
    """Replaces the history with these entries (newest first, as load() gives them)."""
    global _cache
    DIR.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text(
        "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in entries[::-1]),
        encoding="utf-8",
        newline="\n",
    )
    tmp.replace(FILE)
    _cache = (_file_key(), entries)


@_locked
def delete(entry_time: int):
    """Removes the entry with this timestamp."""
    _write([e for e in load() if e.get("time") != entry_time])


@_locked
def clear():
    global _cache
    FILE.unlink(missing_ok=True)
    _cache = ((), [])


@_locked
def prune():
    """Drops dictations older than the `keep` setting allows."""
    days = KEEP.get(keep)
    if not days or not FILE.exists():
        return
    cutoff = (time.time() - days * 86400) * 1000
    # After every dictation: the oldest (first) line says whether there's anything to drop.
    with FILE.open(encoding="utf-8") as f:
        try:
            if json.loads(f.readline()).get("time", 0) >= cutoff:
                return
        except (ValueError, AttributeError):
            pass  # a damaged line: look at them all
    entries = load()
    kept = [e for e in entries if e.get("time", 0) >= cutoff]
    if len(kept) < len(entries):
        _write(kept)


def export(path: Path) -> int:
    """Writes every dictation, oldest first and grouped by day, to a Markdown (.md) or plain
    text file. Returns how many were written."""
    entries = load()[::-1]
    md = Path(path).suffix.lower() == ".md"
    lines = ["# Murmur history", ""] if md else []
    day = None
    for e in entries:
        t = time.localtime(e["time"] / 1000)
        if t[:3] != day:
            day = t[:3]
            heading = time.strftime("%A %d %B %Y", t)
            lines += [f"## {heading}", ""] if md else [heading, "=" * len(heading), ""]
        clock = time.strftime("%I:%M %p", t).lstrip("0")
        text = e.get("text", "").strip()
        if md:
            # Two trailing spaces keep a dictation's own line breaks in Markdown.
            lines += [f"**{clock}** " + text.replace("\n", "  \n"), ""]
        else:
            lines += [f"{clock}  " + text.replace("\n", "\n" + " " * (len(clock) + 2)), ""]
    Path(path).write_text("\n".join(lines), encoding="utf-8")
    return len(entries)


def stats(entries: list[dict]) -> dict:
    """Words dictated, speaking speed (words per minute), the current daily streak, and how
    much faster than typing that was."""
    entries = [e for e in entries if e.get("app") != TRY_IT]
    words = sum(len(e.get("text", "").split()) for e in entries)
    minutes = sum(e.get("audioMs", 0) for e in entries) / 60000
    days = {date.fromtimestamp(e["time"] / 1000) for e in entries if "time" in e}
    streak = 0
    day = date.today()
    # A streak still counts if today's first dictation hasn't happened yet.
    if day not in days:
        day -= timedelta(days=1)
    while day in days:  # by calendar day: a day with a clock change isn't 24 hours
        streak += 1
        day -= timedelta(days=1)
    # Time saved: typing the same words at TYPING_WPM, less the time spent speaking them.
    spoke = minutes > 0.1
    typing = words / TYPING_WPM
    return {"words": words, "wpm": round(words / minutes) if spoke else 0,
            "dictations": len(entries), "streak": streak,
            "timesFaster": round(typing / minutes, 1) if spoke else 0,
            "minutesSaved": round(max(0.0, typing - minutes)) if spoke else 0}


@_locked
def load() -> list[dict]:
    """Newest first. Don't change the entries: they're shared with the next load."""
    global _cache
    _migrate()
    try:
        key = _file_key()
    except FileNotFoundError:
        _cache = ((), [])
        return []
    if _cache[0] != key:
        out = []
        for line in FILE.read_text(encoding="utf-8").splitlines():
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(entry, dict) and entry.get("app") != TRY_IT:
                out.append(entry)
        _cache = (key, out[::-1])
    return list(_cache[1])
