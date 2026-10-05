"""Microphones: the list in Settings, finding the chosen one, and a level meter for the mic
check on Home.

A microphone is remembered by name, because device numbers change when devices come and go.
Devices are listed from Windows' default audio system (MME, as dictation uses), which cuts
names at 31 characters; the full name is taken from another audio system that lists the same
device ("Microphone Array (Realtek(R) Au" -> "... Audio)").
"""
import ctypes
import logging
import threading
from typing import Callable

import sounddevice as sd

from .audio import BLOCK, SR, level

# Windows' stand-ins for "whatever the default is", not real devices.
_ALIASES = ("Microsoft Sound Mapper", "Primary Sound Capture Driver")
_MME_NAME_LENGTH = 31
# The stand-in that is Windows' default recording device at the moment it's opened: "System
# default" follows Windows when a headset connects, which the device PortAudio found default
# when it started doesn't.
_MAPPER = "Microsoft Sound Mapper"
log = logging.getLogger(__name__)
# Restarting PortAudio (refresh) while it lists devices, or with a level meter open, would break them.
_lock = threading.RLock()
_meters = 0  # level meters (Monitor) open
_wave_inputs = None  # how many recording devices Windows had at the last (re)start


def _wave_count() -> int | None:
    try:
        return ctypes.windll.winmm.waveInGetNumDevs()
    except OSError:
        return None


def inputs() -> list[dict]:
    """[{"index", "name"}] of the microphones, in Windows' order. "System default" isn't one of
    them (see find)."""
    with _lock:
        return _inputs()


def _inputs() -> list[dict]:
    devices = sd.query_devices()
    default = sd.default.device[0]
    api = devices[default]["hostapi"] if default is not None and default >= 0 else 0
    out, seen = [], set()
    for i, d in enumerate(devices):
        if d["hostapi"] != api or d["max_input_channels"] < 1 or d["name"].startswith(_ALIASES):
            continue
        name = _full_name(d["name"], devices)
        if name not in seen:
            seen.add(name)
            out.append({"index": i, "name": name})
    return out


def _full_name(name: str, devices) -> str:
    if len(name) < _MME_NAME_LENGTH:
        return name
    longer = [d["name"] for d in devices
              if d["max_input_channels"] > 0 and d["name"].startswith(name) and len(d["name"]) > len(name)]
    return min(longer, key=len) if longer else name


def default_name() -> str | None:
    try:
        d = sd.query_devices(kind="input")
    except sd.PortAudioError:
        return None
    return _full_name(d["name"], sd.query_devices())


def find(name: str) -> int | None:
    """The device number of the microphone called `name`, or for "" (and one that isn't
    connected) Windows' default: its Sound Mapper, or None (PortAudio's default) without one."""
    with _lock:
        try:
            if name:
                found = next((d["index"] for d in _inputs() if d["name"] == name), None)
                if found is not None:
                    return found
            devices = sd.query_devices()
            default = sd.default.device[0]
            api = devices[default]["hostapi"] if default is not None and default >= 0 else 0
            return next((i for i, d in enumerate(devices)
                         if d["hostapi"] == api and d["max_input_channels"] > 0 and d["name"].startswith(_MAPPER)),
                        None)
        except Exception:
            log.warning("Couldn't look up the microphone", exc_info=True)
            return None


def refresh() -> bool:
    """Looks for microphones plugged in or removed since Murmur started. PortAudio only lists
    devices when it starts, so this restarts it: only while no stream is open (dictation's
    callers make sure of theirs; a level meter's is checked here). False if it couldn't."""
    global _wave_inputs
    with _lock:
        if _meters:
            return False
        sd._terminate()
        sd._initialize()
        _wave_inputs = _wave_count()
        return True


def refresh_if_changed() -> bool:
    """refresh(), if Windows' count of recording devices changed since the last one (cheap to
    ask: no restart). True if it refreshed."""
    global _wave_inputs
    with _lock:
        count = _wave_count()
        if _wave_inputs is None:
            _wave_inputs = count  # as PortAudio found them when it started
            return False
        return count != _wave_inputs and refresh()


class Monitor:
    """Reports the mic's loudness (0..1, as dictation.level) about 20 times a second, on the
    audio thread."""

    def __init__(self, on_level: Callable[[float], None]):
        self.on_level = on_level
        self.stream = None

    @property
    def running(self) -> bool:
        return self.stream is not None

    def start(self, device=None) -> bool:
        global _meters
        self.stop()
        with _lock:
            try:
                self.stream = sd.InputStream(
                    samplerate=SR, channels=1, dtype="float32", blocksize=BLOCK, device=device,
                    callback=lambda indata, *_: self.on_level(level(indata[:, 0])),
                )
                self.stream.start()
            except Exception:
                log.warning("Couldn't open the microphone for the level meter", exc_info=True)
                self.stream = None
                return False
            _meters += 1
        return True

    def stop(self):
        global _meters
        if self.stream is not None:
            stream, self.stream = self.stream, None
            with _lock:
                _meters -= 1
                try:  # it may have gone with its device
                    stream.stop()
                    stream.close()
                except Exception:
                    log.warning("Couldn't close the level meter's microphone", exc_info=True)
