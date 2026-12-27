"""User settings in %USERPROFILE%\\.murmur\\settings.json.

Saved crash-safe: written to a temporary file and flushed to disk, then swapped in, with the
version before kept as settings.json.bak. A file that can't be read (cut short by a power cut,
hand-edited) is moved aside rather than overwritten, and the backup used instead: the user's
words, snippets and shortcut are worth more than a clean start.
"""
import copy
import json
import logging
import os

from . import history
from .history import DIR

FILE = DIR / "settings.json"
log = logging.getLogger(__name__)
DEFAULTS = {
    "hotkey": ["rctrl"],
    "theme": "system",  # system, light or dark
    # Engine & AI (parity with Murmur Android 2.1).
    "private_mode": False,
    "provider": "groq",  # Existing users keep the same cloud destination until they opt in.
    "engine_mode": "hybrid",  # hybrid (Groq Cloud + offline fallback) or offline (100% local)
    "cleanup_style": "smart",  # smart, polish or exact
    "cloud_model": "accurate",  # accurate (whisper-large-v3) or fast (whisper-large-v3-turbo)
    "auto_adapt_tone": True,  # adapt tone per app (chat, email, IDE/terminal)
    "language": "en",  # en, hi or auto
    "offline_model": "auto",  # auto (Parakeet EN / Nemotron multilingual), parakeet or nemotron
    # Text cleanup (murmur/pipeline.py).
    "remove_fillers": True,
    "digits": True,
    "voice_commands": True,  # "new line", "new paragraph" (murmur/commands.py)
    "microphone": "",  # a device name; "" is the Windows default (murmur/mics.py)
    "show_bar": True,  # the resting bar at the bottom of the screen
    "sounds": False,  # a soft sound when dictation starts and stops
    "save_memory": False,  # unload the speech model after IDLE_UNLOAD_MIN without dictating
    "reduce_cpu": False,  # use fewer inference threads on the next local model load
    "keep_history": "forever",  # forever, year, month or off (history.KEEP)
    "vocabulary": [],  # names and words to listen for (murmur/vocabulary.py)
    "dictionary": [],  # [heard, write] pairs (murmur/replace.py)
    "learn_fixes": True,  # learn words the user fixes after a dictation (murmur/fixes.py)
    # Fixes seen, by "heard -> write": real-word ones are learned the second time; undone ones never.
    "learned": {"seen": {}, "rejected": []},
    # What learned fixes wrote, so the Words page can mark them (learn.marked: those still there).
    # Kept when one is removed, so undoing that brings its mark back.
    "learned_words": [],
    "snippets": [],  # [trigger, text] pairs (murmur/replace.py)
    "onboarded": False,  # the first-run checklist on Home was dismissed
}
MAX_ITEMS = 1000  # in each list

ENGINE_MODES = ("hybrid", "offline")
CLEANUP_STYLES = ("smart", "polish", "exact")
CLOUD_MODELS = ("accurate", "fast")
LANGUAGES = ("en", "hi", "auto", "hinglish")
OFFLINE_MODELS = ("auto", "parakeet", "nemotron")


def _term(s) -> bool:
    return isinstance(s, str) and 0 < len(s.strip()) <= 100


def _pair(p) -> bool:
    return isinstance(p, list) and len(p) == 2 and all(isinstance(s, str) and 0 < len(s.strip()) <= 5000 for s in p)


def _pairs(v) -> bool:
    return isinstance(v, list) and len(v) <= MAX_ITEMS and all(_pair(p) for p in v)


def _terms(v) -> bool:
    return isinstance(v, list) and len(v) <= MAX_ITEMS and all(_term(s) for s in v)


# Settings the window may change with Bridge.setOption, and what each must look like.
OPTIONS = {
    "private_mode": lambda v: isinstance(v, bool),
    "provider": lambda v: isinstance(v, str) and v in ("groq", "gemini", "live", "auto"),
    "engine_mode": lambda v: isinstance(v, str) and v in ENGINE_MODES,
    "cleanup_style": lambda v: isinstance(v, str) and v in CLEANUP_STYLES,
    "cloud_model": lambda v: isinstance(v, str) and v in CLOUD_MODELS,
    "auto_adapt_tone": lambda v: isinstance(v, bool),
    "language": lambda v: isinstance(v, str) and v in LANGUAGES,
    "offline_model": lambda v: isinstance(v, str) and v in OFFLINE_MODELS,
    "remove_fillers": lambda v: isinstance(v, bool),
    "digits": lambda v: isinstance(v, bool),
    "voice_commands": lambda v: isinstance(v, bool),
    "microphone": lambda v: isinstance(v, str) and len(v) <= 300,
    "show_bar": lambda v: isinstance(v, bool),
    "sounds": lambda v: isinstance(v, bool),
    "save_memory": lambda v: isinstance(v, bool),
    "reduce_cpu": lambda v: isinstance(v, bool),
    "keep_history": lambda v: isinstance(v, str) and v in history.KEEP,
    "vocabulary": _terms,
    "learn_fixes": lambda v: isinstance(v, bool),
    "dictionary": _pairs,
    "snippets": _pairs,
    "onboarded": lambda v: isinstance(v, bool),
}


def _learned(v) -> bool:
    return (isinstance(v, dict) and isinstance(v.get("seen"), dict) and isinstance(v.get("rejected"), list)
            and all(isinstance(k, str) and isinstance(n, int) for k, n in v["seen"].items())
            and all(isinstance(k, str) for k in v["rejected"]))


def _strings(v) -> bool:
    return isinstance(v, list) and len(v) <= MAX_ITEMS and all(isinstance(s, str) for s in v)


def _hotkey(v) -> bool:
    from . import hotkey  # its Windows hooks aren't needed just to check names
    return hotkey.valid(v)


# Settings only Murmur itself changes (or changes by its own calls), checked when read from the file.
INTERNAL = {
    "learned": _learned,
    "learned_words": _strings,
    "hotkey": _hotkey,
    "theme": lambda v: v in ("system", "light", "dark"),
}
# Lists read from the file keep their good items: one bad entry doesn't lose the rest.
_ITEMS = {"vocabulary": _term, "dictionary": _pair, "snippets": _pair, "learned_words": lambda s: isinstance(s, str)}


def valid(key: str, value) -> bool:
    return key in OPTIONS and OPTIONS[key](value)


def _backup():
    return FILE.with_name(FILE.name + ".bak")


def _read(path) -> dict | None:
    """The settings in a file, or None if it's missing or isn't a settings file."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError):
        data = None
    if isinstance(data, dict):
        return data
    log.warning("%s couldn't be read; set aside", path.name)
    try:
        path.replace(path.with_name(path.name + ".broken"))  # kept, in case someone wants it
    except OSError:
        pass
    return None


def load() -> dict:
    data = _read(FILE)
    if data is None:
        data = _read(_backup()) or {}
        if data:
            log.warning("Settings restored from the backup")
    # Someone who dictated before the checklist existed doesn't need it.
    data.setdefault("onboarded", history.FILE.exists())
    checks = {**OPTIONS, **INTERNAL}
    out = copy.deepcopy(DEFAULTS)
    for key, value in data.items():
        if key not in DEFAULTS:
            continue
        if key in _ITEMS and isinstance(value, list):
            value = [x for x in value if _ITEMS[key](x)][:MAX_ITEMS]
        if key not in checks or checks[key](value):
            out[key] = value
        else:
            log.warning("Ignored an invalid %s setting", key)
    return out


def save(settings: dict):
    DIR.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix(".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        f.write(json.dumps(settings, indent=2))
        f.flush()
        os.fsync(f.fileno())  # on disk before it replaces the old file: a power cut leaves one
    if FILE.exists():
        FILE.replace(_backup())
    tmp.replace(FILE)
