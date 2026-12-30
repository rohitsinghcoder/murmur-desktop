# Murmur Desktop — Performance Audit & 2026 Research Roadmap

> Performance-only optimization pass (`perf/latency-memory-networking`). Zero UI/UX redesign; full Windows x64, Windows on ARM64, and CI compatibility (Python 3.11–3.13) preserved.

---

## 1. Implemented Optimizations (Quantified Summary)

### 1.1 History Cache Correctness & Windows CI Reliability (`murmur/history.py`)
| Optimization | Mechanism | Impact |
| --- | --- | --- |
| Inode-aware cache key | `_file_key()` includes `(str(FILE), st_ino, st_mtime_ns, st_size)` | Eliminates false cache hits on atomic file replacements with identical size and coarse mtime. |
| Unconditional stale-cache invalidation | `add()` resets `_cache = ((), [])` whenever `not cached` or post-append `(st_ino, st_size)` diverges | Fixes deterministic Windows Python 3.11 CI flake caused by NTFS ~15.6 ms clock ticks colliding with post-append byte lengths. |
| Consistent LF line endings | `_write()` passes `newline="\n"` | Eliminates Windows `\r\n` vs binary-append `\n` byte-size drift across OSes. |
| Path-keyed `_migrate()` memoization | `_migrated_for = (str(FILE), str(_OLD_FILE))` | Removes 2 redundant `stat()` syscalls on every `add()` and `load()` while remaining monkeypatch-safe in tests. |

### 1.2 Cloud Latency, Networking & Cancel Responsiveness (`gemini.py`, `groq_client.py`, `providers.py`, `dictation.py`)
| Optimization | Mechanism | Estimated Savings |
| --- | --- | --- |
| Shared lazy `ssl.SSLContext` | `groq_client.shared_ssl_context()` initialized on first network call (shared by `GroqClient` and `gemini.Client`) | Eliminates import-time & per-request Windows CryptoAPI cert-store loads (~20–60 ms/request + cleaner offline startup). |
| `TCP_NODELAY=1` | Applied immediately after `conn.connect()` and `websocket.create_connection()` | Saves up to 40–200 ms Nagle / delayed-ACK stalls on small JSON & WebSocket frames. |
| Non-blocking Gemini Live cancel | `_SocketCloser` attached to `CancelHandle` calls `ws.shutdown()` (fallback `ws.close()`) with idempotent guard | Eliminates up to **3,000 ms** Qt UI-thread freeze on Esc/cancel and removes `ssl.SSLSocket` cross-thread race. |
| Gemini REST keep-alive pool | 4-socket LIFO pool (`POOL_MAX_AGE_S = 45.0`) + single stale-socket retry | Saves ~80–180 ms TCP + TLS 1.3 handshake on every back-to-back Gemini REST dictation. |
| Gemini REST compressed upload >5 s | Clips >5 s routed through `audio_encode.encode_for_upload(..., compressed_threshold_s=5)` (WAV kept <=5 s) | Cuts base64 JSON payload by **6–8×** on 6–120 s dictations (e.g., 30 s clip: ~1.28 MB → ~160 KB). |
| Gemini Live preconnect, coalescing & rollover | Preconnect extended to `("gemini", "live")`; 2×50 ms → 100 ms chunk coalescing (flushed before `activityEnd`); `(60, 90, 120)` s rollover | Warms DNS/fallback TLS on press; halves WebSocket JSON+base64 framing rate (20 → 10 msg/s); eliminates ~400 ms WebSocket teardown/re-handshake at 18 s. |
| Groq KV-cache prompt ordering | Static `memory_context` moved before volatile `app_name` and `before_cursor` | Increases Groq prompt-prefix KV cache hits across consecutive dictations (~30–50% lower TTFT). |
| Speculative Groq cleanup pipelining | `_net_pool` bumped `2 → 4` workers; non-final >18 s segments submit `clean_transcript()` immediately upon STT completion (before returning the STT future) | Hides ~150–400 ms LLM cleanup latency per non-final segment behind ongoing speech. |
| Conservative Smart cleanup fast-path | `_needs_llm_cleanup(raw, cfg)` skips LLM in English `smart` mode (no selection) for clean, capitalized, punctuated <=5-word utterances with no fillers/numbers/commands/stutters/corrections | Eliminates **150–350 ms** LLM round-trip + saves LLM RPD quota on short responses (`"Sounds good."`, `"Got it, thanks!"`) while still applying personal dictionary/snippets. |

### 1.3 Audio Wakeup, Local ONNX & Hot-Path Pipeline
| Optimization | Module(s) | Estimated Savings |
| --- | --- | --- |
| Immediate release/cancel wakeup | `recording.py` | `_WAKE` sentinel pushed from `finish()`/cancel + bounded tail timeout cuts **25–50 ms** dead polling wait on every hotkey release. |
| `Session.stopping()` stale-guess fix & dead-silence trim | `dictation.py` | Cancels/queues behind stale in-flight guess instead of leaving an idle 150–200 ms tail gap; trims >0.3 s leading silence on piece 0 with exact timestamp offset. |
| Lazy `sherpa_onnx` import | `engine.py` | Saves **350–900 ms** cold startup and **35–60 MB** RAM in Hybrid Cloud mode. |
| ORT CPU `EnableMemPattern=0` | `engine.py` | Writes `~/.murmur/ort_cpu.cfg` and passes `provider=f"cpu:{cfg_path}"` (fallback `"cpu"`), reclaiming **150–300 MB** permanent ORT peak arena RAM (`sherpa-onnx#4138`). |
| `greedy_search` when no vocab + `default_threads()` | `engine.py`, `dictation.py`, `__main__.py` | **15–25% faster** Parakeet decode when no vocabulary/dictionary is set (auto-reloads `modified_beam_search` if added); physical-core-aware `default_threads()`. |
| Adaptive Nemotron flush + fast 1.12 s warmup | `engine.py`, `recording.py` | Subtracts real trailing silence from 1.2 s flush pad (floor 0.15 s), saving up to **~200–350 ms** on paused releases; warmup drops from 2.7 s (3 chunks) to 1.12 s (1 chunk, ~3× faster). |
| Zero-alloc `db()` + `latency="low"` mic stream | `audio.py`, `dictation.py` | `np.dot(flat, flat)` removes 20 allocs/s; `latency="low"` trims PortAudio capture buffering by ~40–80 ms. |
| Preallocated `encode_wav()` + zero-copy `trim_and_normalize()` | `audio_encode.py` | Cuts WAV encoding from 7 full-clip allocations to 1 preallocated buffer + 1 scratch float32; avoids `.copy()` on normal-volume speech. |
| Fast shallow config snapshot | `dictation.py` | Replaces `copy.deepcopy(config)` (~26× faster on 1,000-term vocab/dictionary configs). |
| Compiled regex caches & O(1) lookups | `replace.py`, `vocabulary.py`, `indic.py`, `numbers.py`, `spell.py`, `__main__.py` | `@lru_cache` regexes + O(1) sentence-start check in `replace.py` (~16× faster); O(1) `_SMALL` dict in `numbers.py`; precompiled regexes in `vocabulary.py`/`indic.py`; `lru_cache(4096)` on `Speller.is_word()`; reuses `dictation.vocab.terms`. |
| Low-overhead Windows hook, DPAPI, clipboard & UIA | `hotkey.py`, `secrets.py`, `inserter.py`, `spacing.py`, `fixes.py` | Hoisted `_KBD_PTR` + idle key fast-path; cached `crypt32`/`kernel32` WinDLL handles; single-lock `_swap_clipboard` + progressive backoff; eliminated duplicate `CurrentIsPassword`; parallel `CaretSnapshot` reuse + `_pending` race fix in `matches()`; non-blocking `Timer` retries in `fixes._start()` (frees single UIA thread immediately). |

---

## 2. 2026 Performance Research Roadmap

Items below require upstream runtime upgrades, model re-export, or platform-specific validation before landing in main:

### 2.1 Single-Encoder Dual-Decoder Hotwords (Parakeet TDT)
- **Current bottleneck:** `engine.tokens()` runs the full FastConformer encoder **twice** in parallel (plain + hotword-steered) whenever `vocab` is non-empty, doubling CPU load and raising RTF from ~0.10 to ~0.14–0.19.
- **Target architecture:** Run the acoustic encoder **once** to produce encoder hidden states $H$, then execute plain greedy decoding and hotword-biased `modified_beam_search` decoding on the same $H$ (the joiner + prediction network accounts for <12% of total FLOPs).
- **Expected gain:** ~45% CPU reduction and ~30–40% latency drop on vocabulary-enabled local dictations with identical `vocabulary.merge()` safety.
- **Blocker:** Requires exposing encoder output caching or dual-stream decoding in `sherpa-onnx` C++/Python bindings (or running encoder via `onnxruntime` directly).

### 2.2 `sherpa-onnx 2.0.x` (2.0.4+) Upgrade
- **Opportunities:** Native `cpu:<cfg>` ORT session options (`EnableMemPattern=0`, `IntraOpSpinning=0`), updated ONNX Runtime 1.21+ kernels (AVX-512 VNNI / ARMv8.2-A `sdot`/`i8mm` speedups), and improved Parakeet TDT / Nemotron streaming memory bounds.
- **Validation needed:** Benchmark RTF, peak private bytes, hotwords accuracy on `scripts/bench_latency.py`, and Windows x64 + native ARM64 wheel availability (signed wheels for Smart App Control).

### 2.3 Windows ML EP (WinML) vs. DirectML
- **DirectML status:** Legacy DirectML EP suffers high dispatch overhead on dynamic-shape autoregressive transducer joiners and lacks NPU support on Copilot+ PCs; frequently slower than 4-thread CPU on short (<5 s) clips.
- **Windows ML (WinML / Windows Copilot Runtime EP, 2025–2026):** Automatically dispatches across Qualcomm QNN, Intel OpenVINO, and NVIDIA TensorRT-RTX EPs via inbox OS providers without shipping multi-hundred-MB GPU runtimes inside `murmur.exe`.
- **Recommendation:** Target WinML EP once `sherpa-onnx` exposes EP plugin registration; keep DirectML out of default builds.

### 2.4 Snapdragon X (ARM64) QNN Static-Shape Nemotron
- **Current status:** Native ARM64 CPU Parakeet already hits ~0.05 RTF; Nemotron streaming runs ~0.18–0.23 RTF on Oryon CPU.
- **Opportunity:** Cache-aware Nemotron 3.5 processes fixed **1120 ms** encoder chunks—ideal for static-shape HTP compilation via Qualcomm QNN EP (`QNN_HTP`), offloading continuous streaming entirely to the 45 TOPS Hexagon NPU at <1 W.
- **Requirements:** Static-shape ONNX export for the 1120 ms chunk + fixed cache tensors, INT8 calibration via AIMET/QNN context binary caching (`~/.murmur/qnn_cache/`).

### 2.5 Intel Core Ultra OpenVINO EP
- **Opportunity:** OpenVINO EP leverages Meteor Lake / Lunar Lake / Arrow Lake integrated Arc GPU and NPU for encoder matmuls and provides aggressive int8 dynamic quantization + weight compression.
- **Trade-off:** First-run IR compilation adds 2–6 s unless `cache_dir` is persisted under `~/.murmur/ov_cache/`. Best gated behind hardware detection on Intel 13th-gen+ / Core Ultra systems.

### 2.6 Neural VAD: Silero VAD v5 vs. TEN-VAD
- **Current heuristic:** Adaptive RMS + rolling 3 s noise floor (`VOICE_DB = -45`, `NOISE_MARGIN_DB = 10`, `HOLD_DB = 6`) is zero-dependency and <0.02 ms/block, but mechanical keyboards, coughs, and desk bumps still register as speech.
- **Candidates:**
  - **Silero VAD v5** (~2 MB ONNX, ~0.3 ms per 32 ms frame on 1 CPU thread): battle-tested, built into `sherpa-onnx`, strong keyboard/fan rejection.
  - **TEN-VAD** (2025–2026 ultra-low-latency neural VAD, ~300 KB): faster speech-end detection (50–100 ms tighter endpointing than Silero v5), directly reducing `CUT_PAUSE_S` and `stop_tail` wait.
- **Target integration:** Run neural VAD asynchronously on 32 ms frames to drive `Session` pause cuts, `OnlineSession` trailing-silence estimation, and cloud dead-silence skipping without blocking the PortAudio callback.

### 2.7 WASAPI Shared-Mode `auto_convert=True`
- **Current behavior:** PortAudio defaults to MME on Windows (40–75 ms open time, ~300 ms driver fade-in on Realtek arrays, higher capture latency).
- **Opportunity:** Selecting WASAPI shared-mode with `sd.WasapiSettings(auto_convert=True)` lets Windows Audio Engine perform hardware-synchronized sample-rate conversion to 16 kHz mono with 10–20 ms capture latency and eliminates MME's 31-character device name truncation.
- **Risk to test:** Bluetooth HFP/HSP headsets switching profile on stream open and exclusive-mode conflicts with conferencing apps (Teams/Zoom/Discord).

### 2.8 Cloud Upload Format Matrix (WAV vs. FLAC vs. MP3 / Opus)
| Clip Duration | Raw 16 kHz PCM WAV | FLAC (lossless) | MP3 (via `libsndfile`) | Opus (24–32 kbps) | Recommended |
| --- | --- | --- | --- | --- | --- |
| <= 5 s | <= 160 KB (0.2 ms enc) | ~70–95 KB (~4 ms) | ~20–30 KB (~12 ms) | ~15–20 KB (~8 ms) | **WAV** (encode cost > upload savings on broadband) |
| 5–30 s | 160 KB–960 KB | ~300–500 KB | ~30–140 KB (~25 ms) | ~20–100 KB | **MP3** (already shipped; Gemini >5 s, Groq >8 s) |
| > 30 s / slow uplink | > 960 KB | > 500 KB | ~140 KB+ | **~100 KB** (best speech SNR/byte) | **Opus/Ogg** (`audio/ogg` supported by Gemini & Groq; evaluate shipping `opus` in `libsndfile` or `ogg/opus`) |

### 2.9 Qt WebEngine `LifecycleState` (`Frozen` / `Discarded`)
- **Current memory strategy:** `MainWindow` is destroyed after `RELEASE_WINDOW_MIN = 5` min closed (`MainWindow.release()`), freeing ~290 MB (~160 MB in-process Chromium + ~130 MB renderer), but reopening pays a full ~1 s WebEngine cold start (and GIL pause requiring `HoldToTalk.rehook()`).
- **Opportunity:** Use `QWebEnginePage.LifecycleState.Frozen` immediately when the window is minimized/hidden to tray (suspends JS timers/animations and trims renderer CPU to 0% with instant resume), transitioning to `Discarded` after 2–3 min before full `release()` at 10–15 min.
- **Compatibility note:** Verify `setLifecycleState` across both `PySide6-WebEngine 6.12` (x64) and `PyQt6-WebEngine` (ARM64) via `qtpy`.

### 2.10 History Storage Crossover: JSONL vs. SQLite (WAL + FTS5)
- **Current JSONL performance:** With in-memory caching + incremental append + inode/size validation, `history.load()` is O(1) (~0.01 ms) on cache hit and ~15–30 ms cold parse at 5,000 entries (~1.5 MB).
- **Crossover point:** Around **15,000–25,000 entries** (~5–8 MB JSONL), full-file rewrite on `delete()`/`prune()` and linear substring search in `ui/web/app.js` cross ~100 ms.
- **Migration trigger:** If power users exceed ~10k entries or ask for paginated history / instant full-text search across years of dictations, migrate to `sqlite3` (stdlib) in `WAL` mode with an `FTS5` virtual table (`bm25()` ranked search, O(log N) deletes/prunes, zero external dependencies), keeping JSONL export/import compatibility.
