"""Downloads the Parakeet speech model (~460 MB download, ~630 MB unpacked) into models/. Safe to re-run.

The download is checked against the archive's SHA-256 (the installer's too, in murmur.iss) and
unpacked beside the model's folder, which it only replaces once complete: an interrupted run
leaves nothing that looks installed.
"""
import hashlib
import shutil
import socket
import sys
import tarfile
import urllib.request
from pathlib import Path

MODEL = "sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8"
URL = f"https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/{MODEL}.tar.bz2"
SHA256 = "157c157bc51155e03e37d2466522a3a737dd9c72bb25f36eb18912964161e1ad"  # = ModelSha256 in murmur.iss
MODELS = Path(__file__).resolve().parent.parent / "models"
# What a complete model has.
FILES = ("encoder.int8.onnx", "decoder.int8.onnx", "joiner.int8.onnx", "tokens.txt")


def progress(blocks, block_size, total):
    done = blocks * block_size
    if total > 0:
        pct = min(100, done * 100 // total)
        sys.stdout.write(f"\r  {done >> 20} / {total >> 20} MB ({pct}%)")
        sys.stdout.flush()


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        while block := f.read(1 << 20):
            digest.update(block)
    return digest.hexdigest()


def main():
    target = MODELS / MODEL
    if all((target / f).exists() for f in FILES):
        print("Model already downloaded.")
        return
    MODELS.mkdir(exist_ok=True)
    part = MODELS / f"{MODEL}.tar.bz2.part"
    print("Downloading the speech model (~460 MB)...")
    socket.setdefaulttimeout(60)  # a stalled download fails rather than hanging for ever
    urllib.request.urlretrieve(URL, part, progress)
    print("\nChecking the download...")
    if sha256(part) != SHA256:
        part.unlink()
        sys.exit("The download was corrupt. Run setup.bat again.")
    print("Unpacking...")
    unpacking = MODELS / ".unpacking"
    shutil.rmtree(unpacking, ignore_errors=True)
    with tarfile.open(part, "r:bz2") as tar:
        tar.extractall(unpacking, filter="data")
    shutil.rmtree(target, ignore_errors=True)  # what an interrupted run left
    (unpacking / MODEL).replace(target)
    shutil.rmtree(unpacking, ignore_errors=True)
    part.unlink()
    print(f"Done: {target}")


if __name__ == "__main__":
    main()
