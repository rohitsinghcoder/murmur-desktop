"""Downloads verified sherpa-onnx speech models (Parakeet TDT 0.6B v2 and Nemotron 3.5 ASR 0.6B).

Downloads into a .part file, checks SHA-256 against the sherpa-onnx release checksum, unpacks into
a staging folder, and atomically moves into place so an interrupted run never leaves a half-installed
model. Safe to call from both scripts/fetch_model.py and the desktop UI.
"""
import hashlib
import shutil
import socket
import tarfile
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from . import engine

RELEASE_BASE = "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models"


@dataclass(frozen=True)
class ModelSpec:
    key: str
    folder: str
    label: str
    size_mb: int
    sha256s: tuple[str, ...]
    files: tuple[str, ...] = ("encoder.int8.onnx", "decoder.int8.onnx", "joiner.int8.onnx", "tokens.txt")

    @property
    def url(self) -> str:
        return f"{RELEASE_BASE}/{self.folder}.tar.bz2"


MODELS: dict[str, ModelSpec] = {
    "parakeet": ModelSpec(
        key="parakeet",
        folder=engine.MODEL_NAME,
        label=engine.MODEL_LABEL,
        size_mb=460,
        # Accept both the original 2025 archive hash (murmur.iss) and the Nov 2026 repacked hash.
        sha256s=(
            "157c157bc51155e03e37d2466522a3a737dd9c72bb25f36eb18912964161e1ad",
            "6fc4426b54aa549a0019b8a75b8dea59164e71790a37ac56a045ad57f915f714",
        ),
    ),
    "nemotron": ModelSpec(
        key="nemotron",
        folder=engine.NEMOTRON_MODEL_NAME,
        label=engine.NEMOTRON_LABEL,
        size_mb=453,
        sha256s=(
            "adbdd5e9fef87300c37cebfcfc4f1ebe56845c860c8a760af0a1dd65ce9beed3",
        ),
    ),
}

ALIASES = {
    "parakeet": "parakeet",
    "parakeet-v2": "parakeet",
    "nemotron": "nemotron",
    "nemotron-3.5": "nemotron",
}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        while block := f.read(1 << 20):
            digest.update(block)
    return digest.hexdigest()


def resolve_spec(name: str) -> ModelSpec:
    key = ALIASES.get(name.strip().lower())
    if not key:
        raise ValueError(f"Unknown model {name!r}. Choose from: {', '.join(sorted(MODELS))}")
    return MODELS[key]


def download_model(
    name: str,
    models_root: Path | None = None,
    on_progress: Callable[[str, int], None] | None = None,
) -> Path:
    """Downloads, verifies, and unpacks a model into models_root. Returns its directory.
    `on_progress(stage, percent)` receives ('downloading'|'verifying'|'unpacking'|'done', 0..100).
    """
    spec = resolve_spec(name)
    root = models_root or engine.MODELS_ROOT
    target = root / spec.folder
    if all((target / f).exists() for f in spec.files):
        if on_progress:
            on_progress("done", 100)
        return target

    root.mkdir(parents=True, exist_ok=True)
    part = root / f"{spec.folder}.tar.bz2.part"

    def hook(blocks: int, block_size: int, total: int):
        if on_progress and total > 0:
            pct = min(99, blocks * block_size * 100 // total)
            on_progress("downloading", pct)

    if on_progress:
        on_progress("downloading", 0)
    prev_timeout = socket.getdefaulttimeout()
    socket.setdefaulttimeout(60)
    try:
        urllib.request.urlretrieve(spec.url, part, hook)
    except Exception:
        part.unlink(missing_ok=True)
        raise
    finally:
        socket.setdefaulttimeout(prev_timeout)

    if on_progress:
        on_progress("verifying", 99)
    digest = sha256_file(part)
    if spec.sha256s and digest not in spec.sha256s:
        part.unlink(missing_ok=True)
        raise ValueError(f"Checksum mismatch for {spec.folder} (got {digest[:16]}…)")

    if on_progress:
        on_progress("unpacking", 99)
    unpacking = root / f".unpacking-{spec.key}"
    shutil.rmtree(unpacking, ignore_errors=True)
    try:
        with tarfile.open(part, "r:bz2") as tar:
            tar.extractall(unpacking, filter="data")
        shutil.rmtree(target, ignore_errors=True)
        (unpacking / spec.folder).replace(target)
    finally:
        shutil.rmtree(unpacking, ignore_errors=True)
        part.unlink(missing_ok=True)

    if on_progress:
        on_progress("done", 100)
    return target
