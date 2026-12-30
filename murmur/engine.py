"""Owns the local speech models via sherpa-onnx:
- NVIDIA Parakeet TDT 0.6B v2 (int8, English): offline transducer with word timestamps & hotwords
  (RTF ~0.10 on Ryzen 5 4600H, best English punctuation).
- NVIDIA Nemotron 3.5 ASR Streaming 0.6B (1120 ms, int8, 40 languages incl. English & Hindi):
  cache-aware streaming transducer with per-stream language conditioning (RTF ~0.23 streamed,
  ~802 MB peak RAM — the largest Nemotron ASR that fits comfortably on a 16 GB laptop).

Only one local model is kept in memory at a time (~0.8-1.0 GB RAM) to stay light on memory.
"""
from __future__ import annotations

import logging
import os
import re
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

from . import vocabulary

if TYPE_CHECKING:
    import sherpa_onnx

log = logging.getLogger(__name__)

SAMPLE_RATE = 16000
MODEL_NAME = "sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8"
NEMOTRON_MODEL_NAME = "sherpa-onnx-nemotron-3.5-asr-streaming-0.6b-1120ms-int8-2026-06-11"
# The installed (frozen) app keeps models with the user's data in ~/.murmur, where the installer
# puts them, so upgrading Murmur doesn't download them again.
FROZEN = getattr(sys, "frozen", False)
MODELS_ROOT = (Path.home() / ".murmur" if FROZEN else Path(__file__).resolve().parent.parent) / "models"
MODEL_DIR = MODELS_ROOT / MODEL_NAME
NEMOTRON_DIR = MODELS_ROOT / NEMOTRON_MODEL_NAME
MODEL_LABEL = "NVIDIA Parakeet TDT 0.6B v2 (int8)"
NEMOTRON_LABEL = "NVIDIA Nemotron 3.5 ASR 0.6B (int8)"
_ORT_CPU_CFG = Path.home() / ".murmur" / "ort_cpu.cfg"

# Nemotron 3.5 streaming quirk: short lead-in silence prevents dropping the first word on clips
# that begin immediately with speech, and tail silence flushes the 1120 ms lookahead window.
_NEMOTRON_LEAD_SILENCE_S = 0.5
_NEMOTRON_TAIL_SILENCE_S = 1.2
_NEMOTRON_MIN_TAIL_SILENCE_S = 0.15
_MULTI_SPACE = re.compile(r"[ \t]{2,}")

_lock = threading.Lock()
_recognizer: sherpa_onnx.OfflineRecognizer | None = None
_nemotron: sherpa_onnx.OnlineRecognizer | None = None
_loaded_kind: str | None = None  # "parakeet" or "nemotron"
_loaded_hotwords: bool = False
# The decode with hotwords runs alongside the plain one: 0.14 s per second of audio for both,
# where one after the other took 0.19 (one alone: 0.10). Same results either way.
_steer = ThreadPoolExecutor(max_workers=1, thread_name_prefix="murmur-steer")


def _physical_cores() -> int:
    """Best-effort physical CPU core count (falls back cleanly on VMs/non-Windows)."""
    logical = os.cpu_count() or 4
    if sys.platform == "win32":
        try:
            import ctypes
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            length = ctypes.c_ulong(0)
            # RelationProcessorCore = 0
            k32.GetLogicalProcessorInformationEx(0, None, ctypes.byref(length))
            if length.value:
                buf = ctypes.create_string_buffer(length.value)
                if k32.GetLogicalProcessorInformationEx(0, buf, ctypes.byref(length)):
                    offset = cores = 0
                    raw = buf.raw
                    while offset + 8 <= length.value:
                        rel = int.from_bytes(raw[offset:offset + 4], "little")
                        size = int.from_bytes(raw[offset + 4:offset + 8], "little")
                        if size <= 0:
                            break
                        if rel == 0:
                            cores += 1
                        offset += size
                    if cores > 0:
                        return cores
        except Exception:
            pass
    return max(1, logical // 2) if logical >= 4 else logical


def default_threads(reduce_cpu: bool = False) -> int:
    """Physical-core-aware intra-op thread budget, capped at 4 (2 when reduce_cpu is on)."""
    logical = os.cpu_count() or 4
    physical = _physical_cores()
    if reduce_cpu:
        return max(1, min(2, physical))
    # Cap at 4 physical cores to avoid SMT contention & L3 thrashing on 6-16 core CPUs, while
    # allowing up to min(4, logical) on small 2c/4t systems.
    return max(1, min(4, max(physical, min(4, logical))))


def _ort_cpu_provider() -> str:
    """Writes ~/.murmur/ort_cpu.cfg with EnableMemPattern=0 (sherpa-onnx#4138) so ORT does not
    permanently hold peak-length decode arenas. Callers fall back to 'cpu' on older builds."""
    try:
        _ORT_CPU_CFG.parent.mkdir(parents=True, exist_ok=True)
        content = "EnableMemPattern=0\n"
        if not _ORT_CPU_CFG.exists() or _ORT_CPU_CFG.read_text(encoding="utf-8") != content:
            _ORT_CPU_CFG.write_text(content, encoding="utf-8", newline="\n")
        return f"cpu:{_ORT_CPU_CFG}"
    except OSError:
        return "cpu"


def _find(directory: Path, prefix: str) -> Path | None:
    files = list(directory.glob(f"{prefix}*.onnx"))
    return min(files, key=lambda f: 0 if "int8" in f.name else 1, default=None)


def is_model_installed(directory: Path = MODEL_DIR) -> bool:
    try:
        names = [p.name.lower() for p in directory.iterdir()]
    except OSError:
        return False
    return "tokens.txt" in names and all(
        any(n.startswith(prefix) and n.endswith(".onnx") for n in names)
        for prefix in ("encoder", "decoder", "joiner")
    )


def is_nemotron_installed(directory: Path | None = None) -> bool:
    target = directory if directory is not None else NEMOTRON_DIR
    return is_model_installed(target)


def any_local_model_installed() -> bool:
    return is_model_installed(MODEL_DIR) or is_nemotron_installed(NEMOTRON_DIR)


def installed_models() -> dict[str, bool]:
    return {"parakeet": is_model_installed(MODEL_DIR), "nemotron": is_nemotron_installed(NEMOTRON_DIR)}


def resolve_offline_model(preference: str = "auto", language: str = "en", *,
                          installed: dict[str, bool] | None = None) -> str:
    """Chooses which local model ('parakeet' or 'nemotron') should run for the given preference
    and language, falling back to whichever local model is installed."""
    if installed is None:
        installed = installed_models()
    has_parakeet = installed["parakeet"]
    has_nemotron = installed["nemotron"]
    pref = (preference or "auto").lower()
    if pref == "nemotron":
        if has_nemotron or not has_parakeet:
            return "nemotron"
        return "parakeet"
    if pref == "parakeet":
        if has_parakeet or not has_nemotron:
            return "parakeet"
        return "nemotron"
    # Auto: Parakeet v2 for English (sharper punctuation + hotwords + 2.5x faster), Nemotron 3.5
    # for Hindi and Auto-detect when installed.
    if language != "en" and has_nemotron:
        return "nemotron"
    if has_parakeet:
        return "parakeet"
    if has_nemotron:
        return "nemotron"
    return "parakeet"


def label_for(kind: str) -> str:
    return NEMOTRON_LABEL if kind == "nemotron" else MODEL_LABEL


def loaded_kind() -> str | None:
    with _lock:
        return _loaded_kind


def _bpe_vocab(directory: Path) -> Path:
    """The model's word pieces with their scores, which sherpa-onnx needs to split hotwords into
    them. Made from tokens.txt: in a BPE model a piece's id is its merge order."""
    path = directory / "bpe.vocab"
    if not path.exists():
        lines = (directory / "tokens.txt").read_text(encoding="utf-8").splitlines()
        pieces = [line.rsplit(" ", 1)[0] for line in lines if line.strip()]
        tmp = path.with_suffix(".tmp")
        tmp.write_text("".join(f"{piece}\t{-i}\n" for i, piece in enumerate(pieces)), encoding="utf-8", newline="\n")
        tmp.replace(path)
    return path


def _build_parakeet(sherpa_onnx, directory: Path, num_threads: int, hotwords: bool, provider: str):
    kwargs = dict(
        encoder=str(_find(directory, "encoder")),
        decoder=str(_find(directory, "decoder")),
        joiner=str(_find(directory, "joiner")),
        tokens=str(directory / "tokens.txt"),
        num_threads=num_threads,
        sample_rate=SAMPLE_RATE,
        feature_dim=128,
        model_type="nemo_transducer",
        decoding_method="modified_beam_search" if hotwords else "greedy_search",
        provider=provider,
    )
    if hotwords:
        kwargs.update(
            max_active_paths=4,
            modeling_unit="bpe",
            bpe_vocab=str(_bpe_vocab(directory)),
            hotwords_score=vocabulary.SCORE,
        )
    return sherpa_onnx.OfflineRecognizer.from_transducer(**kwargs)


def _build_nemotron(sherpa_onnx, target: Path, num_threads: int, provider: str):
    return sherpa_onnx.OnlineRecognizer.from_transducer(
        encoder=str(_find(target, "encoder")),
        decoder=str(_find(target, "decoder")),
        joiner=str(_find(target, "joiner")),
        tokens=str(target / "tokens.txt"),
        num_threads=num_threads,
        sample_rate=SAMPLE_RATE,
        feature_dim=128,
        decoding_method="greedy_search",
        enable_endpoint_detection=False,
        provider=provider,
    )


def load(num_threads: int | None = None, directory: Path = MODEL_DIR, *, hotwords: bool = False) -> sherpa_onnx.OfflineRecognizer:
    """Loads the Parakeet TDT 0.6B v2 offline recognizer (unloading Nemotron if loaded).

    Uses faster greedy_search when no custom vocabulary is configured, switching to
    modified_beam_search when hotwords=True.
    """
    global _recognizer, _nemotron, _loaded_kind, _loaded_hotwords
    threads = default_threads() if num_threads is None else num_threads
    with _lock:
        if _recognizer is not None and (not hotwords or _loaded_hotwords):
            return _recognizer
        if not is_model_installed(directory):
            fix = "Run the Murmur installer again to download it" if FROZEN else "Run scripts/fetch_model.py"
            raise FileNotFoundError(f"Speech model not found in {directory}. {fix}.")
        import sherpa_onnx
        _recognizer = None
        _nemotron = None
        provider = _ort_cpu_provider()
        try:
            _recognizer = _build_parakeet(sherpa_onnx, directory, threads, hotwords, provider)
        except Exception:
            if provider == "cpu":
                raise
            log.info("sherpa-onnx rejected %s; falling back to provider='cpu'", provider)
            _recognizer = _build_parakeet(sherpa_onnx, directory, threads, hotwords, "cpu")
        _loaded_kind = "parakeet"
        _loaded_hotwords = hotwords
        return _recognizer


def load_nemotron(num_threads: int | None = None, directory: Path | None = None) -> sherpa_onnx.OnlineRecognizer:
    """Loads NVIDIA Nemotron 3.5 ASR Streaming 0.6B (1120 ms, int8), unloading Parakeet if loaded."""
    global _recognizer, _nemotron, _loaded_kind, _loaded_hotwords
    target = directory if directory is not None else NEMOTRON_DIR
    threads = default_threads() if num_threads is None else num_threads
    with _lock:
        if _nemotron is not None:
            return _nemotron
        if not is_model_installed(target):
            raise FileNotFoundError(
                f"Nemotron 3.5 model not found in {target}. Run scripts/fetch_model.py nemotron-3.5 or download in Settings."
            )
        import sherpa_onnx
        _recognizer = None
        _loaded_hotwords = False
        provider = _ort_cpu_provider()
        try:
            _nemotron = _build_nemotron(sherpa_onnx, target, threads, provider)
        except Exception:
            if provider == "cpu":
                raise
            log.info("sherpa-onnx rejected %s; falling back to provider='cpu'", provider)
            _nemotron = _build_nemotron(sherpa_onnx, target, threads, "cpu")
        _loaded_kind = "nemotron"
        return _nemotron


def load_warmed(kind: str, reduce_cpu: bool, has_vocab: bool = False):
    """Use the same thread budget on startup, after idle, and for cloud fallback."""
    threads = default_threads(reduce_cpu)
    if kind == "nemotron":
        rec = load_nemotron(num_threads=threads)
        # Warm one 1120 ms streaming chunk without redundant lead/tail silence padding.
        stream = NemotronStream(rec, language="en", lead_silence=False)
        stream.accept(np.zeros(int(SAMPLE_RATE * 1.12), dtype=np.float32))
        stream.finish(tail_s=0.0)
    else:
        if has_vocab:
            try:
                rec = load(num_threads=threads, hotwords=True)
            except TypeError:
                rec = load(num_threads=threads)
        else:
            rec = load(num_threads=threads)
        transcribe(rec, np.zeros(SAMPLE_RATE, dtype=np.float32))
    return rec


def unload():
    """Drops whichever local speech model is loaded, freeing its memory (~670-800 MB)."""
    global _recognizer, _nemotron, _loaded_kind, _loaded_hotwords
    with _lock:
        _recognizer = None
        _nemotron = None
        _loaded_kind = None
        _loaded_hotwords = False


def _decode(rec: sherpa_onnx.OfflineRecognizer, audio: np.ndarray, hotwords: str = "") -> list[tuple[str, float]]:
    stream = rec.create_stream(hotwords) if hotwords else rec.create_stream()
    stream.accept_waveform(SAMPLE_RATE, audio)
    rec.decode_stream(stream)
    return list(zip(stream.result.tokens, stream.result.timestamps))


def _decode_piece(rec, audio, hotwords=""):
    result = _decode(rec, audio, hotwords)
    # A window can start inside a phoneme. Parakeet occasionally returns zero tokens
    # for the entire window in that case. Retry with a short lead-in, preserving times.
    if not result and len(audio) >= SAMPLE_RATE // 2 and np.max(np.abs(audio)) > 0.008:
        lead = SAMPLE_RATE // 5
        result = [(token, max(0.0, t - lead / SAMPLE_RATE))
                  for token, t in _decode(rec, np.pad(audio, (lead, 0)), hotwords)]
    return result


def tokens(rec: sherpa_onnx.OfflineRecognizer, audio: np.ndarray,
           vocab: vocabulary.Vocabulary | None = None) -> list[tuple[str, float]]:
    """The recognised pieces of text for 16 kHz mono audio, each with the time (seconds into the
    audio) it was heard. A piece starting a new word begins with a space, so joining them all
    gives the text. With a vocabulary, its terms are listened for too (see vocabulary.py), which
    takes a second decode, run at the same time. Call from one thread at a time."""
    if len(audio) < SAMPLE_RATE // 10:
        return []
    if not vocab:
        return _decode_piece(rec, audio)
    steered = _steer.submit(_decode_piece, rec, audio, vocab.hotwords)
    plain = _decode_piece(rec, audio)
    return vocab.merge(plain, steered.result())


def transcribe(rec: sherpa_onnx.OfflineRecognizer, audio: np.ndarray,
               vocab: vocabulary.Vocabulary | None = None) -> str:
    """Text for a stretch of 16 kHz mono audio (Parakeet). Call from one thread at a time."""
    return "".join(t for t, _ in tokens(rec, audio, vocab)).strip()


def _clean_nemotron_text(text: str) -> str:
    return _MULTI_SPACE.sub(" ", text).strip()


class NemotronStream:
    """One live streaming dictation on NVIDIA Nemotron 3.5 ASR 0.6B.

    Feeds audio chunks incrementally as the mic delivers them so decoding happens while you speak,
    leaving only a ~230-450 ms flush after release (docs/LANGUAGES.md).
    """

    def __init__(self, rec: sherpa_onnx.OnlineRecognizer, language: str = "en", lead_silence: bool = True):
        self._rec = rec
        self._stream = rec.create_stream()
        lang = "hi" if language == "hinglish" else (language or "en").strip().lower()
        if lang:
            try:
                self._stream.set_option("language", lang)
            except Exception:
                pass
        if lead_silence:
            self.accept(np.zeros(int(SAMPLE_RATE * _NEMOTRON_LEAD_SILENCE_S), dtype=np.float32))

    def accept(self, samples: np.ndarray):
        if len(samples) == 0:
            return
        self._stream.accept_waveform(SAMPLE_RATE, np.asarray(samples, dtype=np.float32))
        while self._rec.is_ready(self._stream):
            self._rec.decode_stream(self._stream)

    def finish(self, tail_s: float = _NEMOTRON_TAIL_SILENCE_S) -> str:
        if tail_s > 0:
            self._stream.accept_waveform(SAMPLE_RATE, np.zeros(int(SAMPLE_RATE * tail_s), dtype=np.float32))
        self._stream.input_finished()
        while self._rec.is_ready(self._stream):
            self._rec.decode_stream(self._stream)
        return _clean_nemotron_text(self._rec.get_result(self._stream))


def transcribe_nemotron(rec: sherpa_onnx.OnlineRecognizer, audio: np.ndarray, language: str = "en") -> str:
    """Transcribes a complete 16 kHz float32 clip on Nemotron 3.5 (used for fallback, retry, speed test)."""
    if len(audio) < SAMPLE_RATE // 10:
        return ""
    stream = NemotronStream(rec, language=language, lead_silence=True)
    step = SAMPLE_RATE // 2
    for i in range(0, len(audio), step):
        stream.accept(audio[i:i + step])
    return stream.finish()
