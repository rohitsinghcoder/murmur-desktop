"""Compare engines on the bundled Parakeet sample. Cloud requests require --cloud."""
import argparse
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

os.environ["OPENBLAS_NUM_THREADS"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import numpy as np
import soundfile as sf

from murmur import dictation, engine, groq_client, providers, secrets, settings
from murmur.selftest import EXPECTED
from scripts.bench_models import edits, memory_mb, normalise


def play(audio, add):
    start = time.perf_counter()
    for i in range(0, len(audio), dictation.BLOCK):
        frame = audio[i:i + dictation.BLOCK]
        time.sleep(max(0, start + (i + len(frame)) / dictation.SR - time.perf_counter()))
        add(frame)
    return time.perf_counter()


def run(mode, audio, language, expected):
    cfg = dict(settings.DEFAULTS, language=language)
    start = time.perf_counter()
    with ThreadPoolExecutor(max_workers=1 if mode == "parakeet" else 2) as pool:
        if mode == "parakeet":
            rec = engine.load()
            engine.transcribe(rec, np.zeros(dictation.SR, np.float32))
            session = dictation.Session(lambda a: engine.tokens(rec, a), pool)
            ready = time.perf_counter()
            release = play(audio, session.add)
            session.stopping()
            text = session.text()
        elif mode == "nemotron":
            rec = engine.load_nemotron()
            stream = engine.NemotronStream(rec, language=language)
            ready = time.perf_counter()
            release = play(audio, stream.accept)
            text = stream.finish()
        else:
            cfg.update(provider=mode.split("-")[0], cleanup_style="exact" if mode.endswith("-raw") else "smart",
                       cloud_model="fast" if mode.endswith("-fast") else "accurate")
            if mode.startswith("groq"):
                cfg["api_key"] = secrets.get_groq_api_key()
            else:
                cfg["gemini_key"] = secrets.get_gemini_api_key()
            if providers.route(cfg) == "offline":
                raise RuntimeError("No credential")
            session = providers.CloudSession(cfg, groq_client.default_client, pool, groq_client.CancelHandle(), None)
            ready = time.perf_counter()
            release = play(audio, session.add)
            result = session.finish()
            text = result.text
            mode = result.label
        elapsed = (time.perf_counter() - release) * 1000
    ref = normalise(expected)
    wer = edits(ref, normalise(text)) / max(1, len(ref))
    print(f"{mode:42} {ready-start:6.2f}s {elapsed:6.0f}ms {wer:6.1%}  {memory_mb()[0]} MiB", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cloud", action="store_true", help="Send sample to configured Google and Groq services")
    parser.add_argument("--clip", type=Path, help="Optional 16 kHz mono WAV. --cloud uploads this clip instead.")
    parser.add_argument("--reference", type=Path, help="UTF-8 reference text for --clip")
    parser.add_argument("--language", default="en")
    args = parser.parse_args()
    if args.clip and not args.reference:
        parser.error("--clip requires --reference")
    audio, rate = sf.read(args.clip or engine.MODEL_DIR / "test_wavs/0.wav", dtype="float32")
    if audio.ndim != 1 or rate != dictation.SR:
        parser.error("Use a mono 16 kHz WAV.")
    expected = args.reference.read_text(encoding="utf8") if args.clip else EXPECTED
    modes = ["parakeet", "nemotron"]
    if args.cloud:
        modes += ["groq-raw", "groq", "groq-fast", "gemini-raw", "gemini", "live"]
    print("Model                                      Startup  Release   WER   Process peak")
    for mode in modes:
        try:
            run(mode, audio, args.language, expected)
        except Exception as e:
            print(mode, type(e).__name__, getattr(e, "code", ""), flush=True)
        finally:
            engine.unload()


if __name__ == "__main__":
    main()
