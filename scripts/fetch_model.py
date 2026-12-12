"""Downloads verified speech models (~460 MB download, ~630-650 MB unpacked) into models/.

    python scripts/fetch_model.py                # Parakeet TDT 0.6B v2 (default English model)
    python scripts/fetch_model.py nemotron-3.5   # Nemotron 3.5 ASR 0.6B (40 languages, Hindi + English)
    python scripts/fetch_model.py all            # Both local models

Safe to re-run: already-downloaded models are skipped.
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from murmur import model_download  # noqa: E402

# Kept at module level for backwards compatibility with scripts/tests.
MODEL = model_download.MODELS["parakeet"].folder
URL = model_download.MODELS["parakeet"].url
SHA256 = model_download.MODELS["parakeet"].sha256s[0]  # = ModelSha256 in murmur.iss
MODELS = ROOT / "models"
FILES = model_download.MODELS["parakeet"].files


def sha256(path: Path) -> str:
    return model_download.sha256_file(path)


def _fetch(name: str):
    spec = model_download.resolve_spec(name)
    target = MODELS / spec.folder
    if all((target / f).exists() for f in spec.files):
        print(f"{spec.label}: already downloaded ({target}).")
        return

    print(f"Downloading {spec.label} (~{spec.size_mb} MB)...")
    last = {"stage": "", "pct": -1}

    def on_progress(stage: str, pct: int):
        if stage == "downloading":
            if pct != last["pct"]:
                last["pct"] = pct
                sys.stdout.write(f"\r  {pct}%")
                sys.stdout.flush()
        elif stage != last["stage"]:
            last["stage"] = stage
            if stage == "verifying":
                print("\nChecking the download...")
            elif stage == "unpacking":
                print("Unpacking...")

    try:
        out = model_download.download_model(name, models_root=MODELS, on_progress=on_progress)
    except ValueError as e:
        sys.exit(f"{e}. Run setup.bat again.")
    print(f"Done: {out}")


def main():
    args = sys.argv[1:]
    if not args:
        targets = ["parakeet"]
    elif args == ["all"]:
        targets = ["parakeet", "nemotron"]
    else:
        targets = args
    for name in targets:
        _fetch(name)


if __name__ == "__main__":
    main()
