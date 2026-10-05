import pytest

from murmur import mics

# What PortAudio lists on a typical laptop: MME (0) cuts names at 31 characters, DirectSound (1)
# and WASAPI (2) list the same devices in full.
DEVICES = [
    {"name": "Microsoft Sound Mapper - Input", "hostapi": 0, "max_input_channels": 2},
    {"name": "Microphone Array (Realtek(R) Au", "hostapi": 0, "max_input_channels": 2},
    {"name": "Microphone (USB Mic)", "hostapi": 0, "max_input_channels": 1},
    {"name": "Speakers (Realtek(R) Audio)", "hostapi": 0, "max_input_channels": 0},
    {"name": "Primary Sound Capture Driver", "hostapi": 1, "max_input_channels": 2},
    {"name": "Microphone Array (Realtek(R) Audio)", "hostapi": 1, "max_input_channels": 2},
    {"name": "Microphone Array (Realtek(R) Audio)", "hostapi": 2, "max_input_channels": 2},
]


@pytest.fixture
def devices(monkeypatch):
    monkeypatch.setattr(mics.sd, "query_devices", lambda *a, **k: DEVICES)
    monkeypatch.setattr(mics.sd.default, "device", [1, 3])


def test_inputs_are_real_mics_with_full_names(devices):
    assert mics.inputs() == [{"index": 1, "name": "Microphone Array (Realtek(R) Audio)"},
                             {"index": 2, "name": "Microphone (USB Mic)"}]


def test_find_by_name(devices):
    assert mics.find("Microphone (USB Mic)") == 2
    assert mics.find("Microphone Array (Realtek(R) Audio)") == 1


def test_missing_mic_falls_back_to_default(devices):
    # Windows' default is its Sound Mapper, which follows Windows when a headset connects (the
    # device PortAudio found default when it started doesn't).
    assert mics.find("Headset (Bluetooth)") == 0
    assert mics.find("") == 0


def test_without_a_sound_mapper_the_default_is_portaudios(devices, monkeypatch):
    monkeypatch.setattr(mics.sd, "query_devices", lambda *a, **k: DEVICES[1:])
    monkeypatch.setattr(mics.sd.default, "device", [0, 2])
    assert mics.find("") is None


def test_devices_are_looked_for_again_only_when_windows_count_changes(monkeypatch):
    counts, restarts = iter([2, 2, 3, 3]), []  # (a refresh counts them again)
    monkeypatch.setattr(mics, "_wave_count", lambda: next(counts))
    monkeypatch.setattr(mics, "_wave_inputs", None)
    monkeypatch.setattr(mics.sd, "_terminate", lambda: restarts.append("stop"))
    monkeypatch.setattr(mics.sd, "_initialize", lambda: restarts.append("start"))
    assert not mics.refresh_if_changed()  # the first look: as PortAudio found them
    assert not mics.refresh_if_changed()
    assert mics.refresh_if_changed() and restarts == ["stop", "start"]


def test_no_restart_while_a_level_meter_is_open(monkeypatch):
    monkeypatch.setattr(mics, "_meters", 1)
    monkeypatch.setattr(mics.sd, "_terminate", lambda: pytest.fail("restarted under an open meter"))
    assert not mics.refresh()
