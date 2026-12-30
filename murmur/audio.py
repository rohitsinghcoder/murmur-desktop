"""The audio Murmur listens to: 16 kHz mono, read in 50 ms blocks, and how loud it is."""
import math

import numpy as np

SR = 16000  # the speech model's sample rate (engine.SAMPLE_RATE)
BLOCK = SR // 20  # 50 ms


def db(chunk: np.ndarray) -> float:
    n = chunk.size
    if not n:
        return -120.0
    flat = chunk if chunk.ndim == 1 else chunk.ravel()
    rms = math.sqrt(max(0.0, float(np.dot(flat, flat))) / n)
    return 20 * math.log10(rms + 1e-6)


def level(chunk: np.ndarray) -> float:
    return meter_level(db(chunk))


def meter_level(volume: float) -> float:
    """Loudness of a chunk mapped to 0..1: room noise (about -52 dB on a laptop mic) stays at 0,
    quiet speech (-40 dB) is about 0.3, and loud speech (-20 dB) fills it."""
    return min(1.0, max(0.0, (volume + 50) / 30))
