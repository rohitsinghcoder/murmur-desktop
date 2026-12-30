"""Prepares recorded 16 kHz mono float PCM for fast, accurate cloud transcription.

Port of the Android app's AudioEncoder.kt:
- trims dead silence from the edges (reduces upload size and prevents Whisper hallucinations),
- gently boosts quiet speech so distant or soft voice is still heard clearly,
- packs short clips (<= 8 s) as zero-overhead WAV and longer clips (> 8 s) as compact MP3
  (~6-8x smaller, encoded in memory via libsndfile) with automatic fallback to WAV.
"""
import io
import struct
import wave
from dataclasses import dataclass

import numpy as np

from .audio import SR

FRAME_MS = 20
HEAD_PAD_MS = 200
TAIL_PAD_MS = 250
SPEECH_RMS_THRESHOLD = 0.0055
MIN_PEAK_RMS = 0.008
COMPRESSED_THRESHOLD_S = 8


@dataclass(frozen=True)
class PreparedAudio:
    samples: np.ndarray
    peak_rms: float


@dataclass(frozen=True)
class EncodedAudio:
    data: bytes
    filename: str
    mime_type: str
    duration_ms: int
    peak_rms: float


def trim_and_normalize(samples: np.ndarray, sample_rate: int = SR) -> PreparedAudio:
    """Removes leading/trailing silence and gently normalizes quiet speech.
    Returns empty samples when the clip contains no audible speech."""
    arr = np.asarray(samples, dtype=np.float32).reshape(-1)
    if arr.size == 0:
        return PreparedAudio(np.zeros(0, dtype=np.float32), 0.0)

    frame_size = max(1, sample_rate * FRAME_MS // 1000)

    first_speech = -1
    last_speech = -1
    max_rms = 0.0

    # Vectorized RMS across full frames, plus any trailing partial frame.
    full = (arr.size // frame_size) * frame_size
    if full > 0:
        # Accumulate in double precision without two clip-sized float64 buffers.
        blocks = arr[:full].reshape(-1, frame_size)
        energy = np.einsum("ij,ij->i", blocks, blocks, dtype=np.float64)
        rms_vals = np.sqrt(energy / frame_size)
    else:
        rms_vals = np.zeros(0, dtype=np.float64)

    if full < arr.size:
        tail = arr[full:].astype(np.float64)
        tail_rms = float(np.sqrt(np.mean(tail * tail)))
        rms_list = np.append(rms_vals, tail_rms)
    else:
        rms_list = rms_vals

    if rms_list.size > 0:
        max_rms = float(np.max(rms_list))
        voiced = np.flatnonzero(rms_list >= SPEECH_RMS_THRESHOLD)
        if voiced.size > 0:
            first_speech = int(voiced[0])
            last_speech = int(voiced[-1])

    if first_speech < 0 or max_rms < MIN_PEAK_RMS:
        return PreparedAudio(np.zeros(0, dtype=np.float32), max_rms)

    head_pad = sample_rate * HEAD_PAD_MS // 1000
    tail_pad = sample_rate * TAIL_PAD_MS // 1000
    start = max(0, first_speech * frame_size - head_pad)
    end = min(arr.size, (last_speech + 1) * frame_size + tail_pad)
    sliced = arr[start:end]

    # Gently boost quiet/distant recordings without amplifying pure background hiss.
    peak = max(float(sliced.max()), -float(sliced.min()))
    if 0.015 <= peak <= 0.30:
        gain = min(0.72 / peak, 4.5)
        sliced = sliced * np.float32(gain)
        np.clip(sliced, -1.0, 1.0, out=sliced)

    return PreparedAudio(sliced, max_rms)


def encode_wav(samples: np.ndarray, sample_rate: int = SR) -> bytes:
    """Packs float PCM (-1..1) into a standard 16-bit mono PCM WAV byte string."""
    arr = np.asarray(samples, dtype=np.float32).reshape(-1)
    data_bytes = arr.size * 2
    out = bytearray(44 + data_bytes)
    struct.pack_into(
        "<4sI4s4sIHHIIHH4sI",
        out,
        0,
        b"RIFF",
        36 + data_bytes,
        b"WAVE",
        b"fmt ",
        16,
        1,
        1,
        sample_rate,
        sample_rate * 2,
        2,
        16,
        b"data",
        data_bytes,
    )
    if arr.size:
        dst = np.frombuffer(out, dtype="<i2", count=arr.size, offset=44)
        scaled = np.empty(arr.size, dtype=np.float32)
        np.clip(arr, -1.0, 1.0, out=scaled)
        scaled *= 32767.0
        np.trunc(scaled, out=scaled)
        np.copyto(dst, scaled, casting="unsafe")
    return bytes(out)


def wav_bytes_to_floats(data: bytes) -> np.ndarray:
    """Reads 16-bit mono WAV bytes back into float32 PCM (-1..1)."""
    if len(data) <= 44:
        return np.zeros(0, dtype=np.float32)
    try:
        with wave.open(io.BytesIO(data), "rb") as w:
            frames = w.readframes(w.getnframes())
            channels = w.getnchannels()
        ints = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
        if channels > 1:
            ints = ints.reshape(-1, channels).mean(axis=1)
        return ints
    except Exception:
        # Fallback to raw 44-byte header skip matching Android wavBytesToFloats.
        count = (len(data) - 44) // 2
        if count <= 0:
            return np.zeros(0, dtype=np.float32)
        return np.frombuffer(data, dtype="<i2", count=count, offset=44).astype(np.float32) / 32768.0


def _encode_mp3(samples: np.ndarray, sample_rate: int = SR) -> bytes | None:
    try:
        import soundfile as sf
        buf = io.BytesIO()
        sf.write(buf, samples, sample_rate, format="MP3")
        out = buf.getvalue()
        return out if out else None
    except Exception:
        return None


def encode_for_upload(
    prepared: PreparedAudio,
    sample_rate: int = SR,
    compressed_threshold_s: float = COMPRESSED_THRESHOLD_S,
) -> EncodedAudio:
    """Encodes trimmed PCM into the fastest compact upload format (WAV <= threshold, MP3 > threshold)."""
    duration_ms = int(prepared.samples.size * 1000 // sample_rate)
    if prepared.samples.size > sample_rate * compressed_threshold_s:
        compressed = _encode_mp3(prepared.samples, sample_rate)
        if compressed:
            return EncodedAudio(
                data=compressed,
                filename="audio.mp3",
                mime_type="audio/mpeg",
                duration_ms=duration_ms,
                peak_rms=prepared.peak_rms,
            )
    return EncodedAudio(
        data=encode_wav(prepared.samples, sample_rate),
        filename="audio.wav",
        mime_type="audio/wav",
        duration_ms=duration_ms,
        peak_rms=prepared.peak_rms,
    )
