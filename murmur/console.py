"""Try dictation in the terminal: Enter to start, Enter to stop.

    python -m murmur.console
"""
import os

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")  # as in __main__.py

import threading
import time

from . import dictation, engine


def main():
    print("Loading the speech model...")
    t0 = time.perf_counter()
    rec = engine.load()
    print(f"Loaded in {time.perf_counter() - t0:.1f}s.")
    done = threading.Event()

    def finished(text, audio_ms, latency_ms, tag=None):
        print(f"\n{text}\n({audio_ms / 1000:.1f}s audio, ready {latency_ms} ms after you stopped)\n")
        done.set()

    def error(message):
        print(f"\n{message}")
        done.set()

    def silent():
        error("The microphone recorded only silence: is it muted, or blocked in Windows' privacy settings?")

    d = dictation.Dictation(rec, on_done=finished, on_error=error, on_silent=silent)
    while True:
        if input("Press Enter to speak (q to quit): ").strip().lower() == "q":
            return
        done.clear()
        d.listen()
        input("Listening... press Enter to stop.")
        d.finish()
        done.wait()


if __name__ == "__main__":
    main()
