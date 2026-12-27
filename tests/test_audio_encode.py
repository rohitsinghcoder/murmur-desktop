"""Unit tests for murmur.audio_encode (port of Android AudioEncoderTest.kt + MP3 compression)."""
import numpy as np

from murmur import audio_encode
from murmur.audio import SR


def _tone(secs: float, amp: float = 0.2, freq: float = 300.0) -> np.ndarray:
    t = np.arange(int(secs * SR), dtype=np.float32) / SR
    return (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def test_trim_removes_leading_and_trailing_silence():
    clip = np.concatenate([
        np.zeros(int(2.0 * SR), dtype=np.float32),
        _tone(1.0, amp=0.25),
        np.zeros(int(2.0 * SR), dtype=np.float32),
    ])
    prep = audio_encode.trim_and_normalize(clip, SR)
    # 1.0 s speech + 0.2 s head + 0.25 s tail ~= 1.45 s, much shorter than 5.0 s.
    assert 1.3 * SR <= prep.samples.size <= 1.6 * SR
    assert prep.peak_rms > 0.1


def test_trim_returns_empty_for_silent_audio():
    prep = audio_encode.trim_and_normalize(np.zeros(SR, dtype=np.float32), SR)
    assert prep.samples.size == 0
    assert prep.peak_rms == 0.0


def test_trim_keeps_partial_last_frame_without_mutating_retry_audio():
    clip = np.zeros(SR + 17, np.float32)
    clip[-17:] = -0.04
    original = clip.copy()
    prepared = audio_encode.trim_and_normalize(clip)
    assert np.isclose(prepared.peak_rms, 0.04)
    assert np.allclose(prepared.samples[-17:], -0.18)
    assert np.array_equal(original, clip)


def test_trim_boosts_quiet_speech_without_clipping():
    quiet = _tone(1.0, amp=0.04)
    prep = audio_encode.trim_and_normalize(quiet, SR)
    assert prep.samples.size > 0
    peak = float(np.max(np.abs(prep.samples)))
    assert peak > 0.15
    assert peak <= 1.0


def test_wav_encode_and_decode_roundtrip():
    src = _tone(0.5, amp=0.5)
    wav = audio_encode.encode_wav(src, SR)
    assert wav[:4] == b"RIFF" and wav[8:12] == b"WAVE"
    assert len(wav) == 44 + src.size * 2
    decoded = audio_encode.wav_bytes_to_floats(wav)
    assert decoded.size == src.size
    assert float(np.max(np.abs(decoded - src))) < 1e-3


def test_encode_for_upload_uses_wav_for_short_and_mp3_for_long_clips():
    short_prep = audio_encode.trim_and_normalize(_tone(2.0, amp=0.3), SR)
    short_enc = audio_encode.encode_for_upload(short_prep, SR)
    assert short_enc.filename == "audio.wav"
    assert short_enc.mime_type == "audio/wav"

    long_prep = audio_encode.trim_and_normalize(_tone(10.0, amp=0.3), SR)
    long_enc = audio_encode.encode_for_upload(long_prep, SR)
    assert long_enc.filename == "audio.mp3"
    assert long_enc.mime_type == "audio/mpeg"
    # MP3 should be dramatically smaller than raw 10 s 16-bit PCM WAV (~320 KB).
    assert len(long_enc.data) < 100_000
