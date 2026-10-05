"""The wait that matters: from letting go of the hotkey to the text, with dictation.Session fed in
real time (50 ms blocks, as from the mic), so its background work happens as it would.

    python scripts/bench_latency.py                 # scenarios made from the model's sample
    python scripts/bench_latency.py my.wav --reps 5 # your own recordings too (16 kHz mono)

Prints the median wait per scenario, and how much audio was decoded for each second of speech
(work thrown away when speech went on after a background guess). bench.py measures the model's
raw speed instead.
"""
import os

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")  # as in murmur/__main__.py

import argparse  # noqa: E402
import statistics  # noqa: E402
import sys  # noqa: E402
import time  # noqa: E402
from concurrent.futures import ThreadPoolExecutor  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402
import soundfile as sf  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from murmur import dictation, engine  # noqa: E402
from murmur.audio import BLOCK, SR, db  # noqa: E402

ROOM_DB = -58  # a quiet room on a laptop mic


def room(secs: float, seed=0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return (10 ** (ROOM_DB / 20) * rng.standard_normal(int(secs * SR))).astype(np.float32)


def trimmed(audio: np.ndarray) -> np.ndarray:
    """Without the quiet after the last word, so the release gap is what the scenario says."""
    frames = audio[: len(audio) // BLOCK * BLOCK].reshape(-1, BLOCK)
    loud = [i for i, f in enumerate(frames) if db(f) > dictation.VOICE_DB]
    return audio[: (loud[-1] + 1) * BLOCK] if loud else audio


def first_sentence(audio: np.ndarray) -> np.ndarray:
    """Up to the first pause of 0.15 s after at least 1.5 s: a short dictation."""
    frames = audio[: len(audio) // BLOCK * BLOCK].reshape(-1, BLOCK)
    quiet = 0
    for i, f in enumerate(frames):
        quiet = quiet + 1 if db(f) <= dictation.VOICE_DB else 0
        if quiet >= 3 and i * BLOCK >= 1.5 * SR:
            return trimmed(audio[: (i + 1) * BLOCK])
    return trimmed(audio)


def dictate(rec, speech: np.ndarray, gap: float) -> tuple[float, float]:
    """One dictation, released `gap` s after the last word: (ms from release to text, seconds
    decoded per second of speech)."""
    decoded = []

    def decode(audio):
        decoded.append(len(audio) / SR)
        return engine.tokens(rec, audio)

    release = len(speech) + round(gap * SR / BLOCK) * BLOCK
    stop = release + round(dictation.TAIL_S * SR / BLOCK) * BLOCK
    audio = np.concatenate([speech, np.zeros(stop - len(speech), np.float32)])
    audio = audio + room(len(audio) / SR)
    with ThreadPoolExecutor(max_workers=1) as executor:
        session = dictation.Session(decode, executor)
        start = time.perf_counter()
        for i in range(0, stop, BLOCK):
            due = start + (i + BLOCK) / SR
            time.sleep(max(0.0, due - time.perf_counter()))
            session.add(audio[i:i + BLOCK])
            if i + BLOCK == release and hasattr(session, "stopping"):
                session.stopping()
        session.text()
        waited = (time.perf_counter() - (start + release / SR)) * 1000
    return waited, sum(decoded) / (len(speech) / SR)


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("wavs", nargs="*", type=Path, help="your own recordings (16 kHz mono)")
    parser.add_argument("--reps", type=int, default=3)
    args = parser.parse_args()

    sample, _ = sf.read(engine.MODEL_DIR / "test_wavs" / "0.wav", dtype="float32")
    sample = trimmed(sample)
    long = np.concatenate([np.concatenate([sample, room(0.4, i)]) for i in range(3)])
    long = trimmed(long)
    scenarios = [
        (f"short ({len(first_sentence(sample)) / SR:.1f} s), let go at once", first_sentence(sample), 0.05),
        ("short, let go after 0.15 s", first_sentence(sample), 0.15),
        ("short, let go after 0.5 s", first_sentence(sample), 0.5),
        (f"sample ({len(sample) / SR:.1f} s), let go after 0.15 s", sample, 0.15),
        (f"long ({len(long) / SR:.0f} s), let go after 0.15 s", long, 0.15),
        ("long, a 2 s pause, then let go", long, 2.0),
    ]
    for wav in args.wavs:
        audio, rate = sf.read(wav, dtype="float32", always_2d=True)
        if rate != SR:
            sys.exit(f"{wav}: {rate} Hz; the model takes {SR} Hz")
        scenarios.append((f"{wav.name}, let go after 0.15 s", trimmed(audio[:, 0]), 0.15))

    rec = engine.load()
    engine.transcribe(rec, np.zeros(SR, np.float32))  # warm-up, as the app does
    print(f"{'scenario':48} {'wait (median)':>14} {'decoded/speech':>15}")
    for name, speech, gap in scenarios:
        runs = [dictate(rec, speech, gap) for _ in range(args.reps)]
        waits, work = zip(*runs)
        print(f"{name:48} {statistics.median(waits):11.0f} ms {statistics.median(work):14.1f}x")


if __name__ == "__main__":
    main()
