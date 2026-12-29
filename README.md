<div align="center">

<img src="assets/murmur.png" width="76" alt="Murmur Desktop icon">

<h1>Murmur Desktop</h1>

<p><strong>Fast AI and private offline voice typing for Windows (x64 &amp; ARM64).</strong><br>
Hold <strong>Right Ctrl</strong>, speak, and release — clean, punctuated text lands straight into any app.</p>

<p>
  <a href="https://github.com/rohitsinghcoder/murmur-desktop/releases/tag/v0.4.0"><img src="https://img.shields.io/github/v/release/rohitsinghcoder/murmur-desktop?style=flat-square&label=release&color=E86A33" alt="Latest release"></a>
  <a href="https://github.com/rohitsinghcoder/murmur-desktop/actions/workflows/tests.yml"><img src="https://img.shields.io/github/actions/workflow/status/rohitsinghcoder/murmur-desktop/tests.yml?branch=main&style=flat-square&label=tests" alt="Tests workflow status"></a>
  <img src="https://img.shields.io/badge/Windows-10%20%7C%2011%20(x64%20%26%20ARM64)-0078D4?style=flat-square&logo=windows&logoColor=white" alt="Windows 10 and 11 x64 and ARM64">
  <img src="https://img.shields.io/badge/Python-3.11%E2%80%933.13-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.11 to 3.13">
  <a href="LICENSE"><img src="https://img.shields.io/github/license/rohitsinghcoder/murmur-desktop?style=flat-square&color=555555" alt="MIT License"></a>
</p>

<p>
  Windows companion to <a href="https://github.com/rohitsinghcoder/Murmur">Murmur for Android</a>
</p>

<p>
  <strong><a href="https://github.com/rohitsinghcoder/murmur-desktop/releases/tag/v0.4.0">Download for Windows x64</a></strong> ·
  <strong><a href="https://github.com/rohitsinghcoder/murmur-desktop/releases/download/v0.4.0/Murmur-Desktop-Tour.mp4">Watch interface tour (MP4)</a></strong> ·
  <a href="https://rohit-singh-dev.vercel.app/#project/murmur-desktop">Portfolio ↗</a> ·
  <a href="https://github.com/rohitsinghcoder/murmur-desktop/issues/new/choose">Report a bug</a> ·
  <a href="CONTRIBUTING.md">Contribute</a>
</p>

<p>
  <a href="#features">Features</a> ·
  <a href="#screenshots">Screenshots</a> ·
  <a href="#how-it-works">How It Works</a> ·
  <a href="#speech-engines">Speech Engines</a> ·
  <a href="#getting-started">Getting Started</a> ·
  <a href="#using-murmur">Using Murmur</a> ·
  <a href="#privacy--security">Privacy &amp; Security</a> ·
  <a href="#development--testing">Development</a>
</p>

<br>

<a href="docs/screens/cover.webp">
  <img src="docs/screens/cover.webp" width="840" alt="Murmur Desktop on Windows showing the dark home screen with local Parakeet v2 offline status and the floating voice-level dictation bar">
</a>
<br>
<sub>Dark-mode Home screen and floating dictation bar showing live voice levels, elapsed time, cancel, and stop controls. Previews and the <a href="https://github.com/rohitsinghcoder/murmur-desktop/releases/download/v0.4.0/Murmur-Desktop-Tour.mp4">interface tour</a> use sample audio levels and dictation history.</sub>

</div>

---

## Overview

Most voice-typing tools make you trade away privacy, overwrite your clipboard, or wait seconds after you finish speaking. Murmur Desktop sits quietly in the Windows system tray and listens only while you hold **Right Ctrl** (or double-tap for hands-free). It hides transcription latency behind pause-aware chunking or live streaming, restores every clipboard format after pasting, and runs completely on-device via NVIDIA Parakeet or Nemotron when offline or in **Private mode**.

## Features

- **Hybrid Cloud + On-Device Fallback** — Dictate with Google **Gemini** (`gemini-transcribe-1` & streaming `gemini-transcribe-live-1`), **Groq** (`whisper-large-v3` / `whisper-large-v3-turbo` with `qwen/qwen3.8-27b` or `openai/gpt-oss-20b` cleanup), or 100% locally via **NVIDIA Parakeet TDT 0.6B v2** and **NVIDIA Nemotron 3.5 ASR 0.6B** through `sherpa-onnx`.
- **Sub-Second Release-to-Paste** — Background decoding at natural speech pauses keeps release latency around **0.2 s** on a Ryzen 5 4600H (RTF ~0.10 on x64, ~0.05 native on Snapdragon X ARM64), even after long utterances.
- **In-Place Voice-Edit** — Highlight text in any non-password field and dictate an edit instruction; the floating bar glows violet, applies the edit in compatible cloud modes, and offers **Copy** if focus moved to another window.
- **Custom Dictionary & Auto-Learning** — Add names, jargon, and "heard as" corrections that feed into Whisper prompt biasing, AI cleanup context, and dual-decode offline hotwords. Murmur also watches local edits for two minutes after a paste to learn recurring fixes automatically.
- **Voice Snippets & Commands** — Expand spoken triggers into reusable single- or multi-line text, and say `"new line"` or `"new paragraph"` inline.
- **Clipboard-Preserving Paste** — Pastes cleanly into native and Electron apps, restores your full clipboard afterward (text, rich text, images, files), and keeps dictated text out of **Win+V** history.
- **Searchable History & Stats** — Browse history grouped by day with `Ctrl+F` search, per-app filters, engine tags, speaking speed (WPM), word count, streak, and estimated time saved.
- **Native Windows x64 & ARM64** — Runs with PySide6 (LGPL) on x64 and natively with PyQt6 (GPL) on Windows on ARM via `qtpy`, with Light, Dark, and System-matched themes.

## Screenshots

All six application views below are captured at `1350×900` (3:2) using sample history and settings. Click any image to view it at full resolution.

<table>
  <tr>
    <td width="50%" align="center" valign="top">
      <a href="docs/screens/win-home.webp"><img src="docs/screens/win-home.webp" width="100%" alt="Murmur Desktop light theme Home screen showing speaking stats, search bar, app filter, and tagged Cloud, Voice Edit, and Offline dictations"></a><br>
      <sub><strong>Home (light theme)</strong> — Speaking stats, <code>Ctrl+F</code> search, app filter, and engine source tags</sub>
    </td>
    <td width="50%" align="center" valign="top">
      <a href="docs/murmur-home.png"><img src="docs/murmur-home.png" width="100%" alt="Murmur Desktop dark theme Home screen running Parakeet v2 offline with Right Ctrl shortcut and formatted Indian rupee dictation"></a><br>
      <sub><strong>Home (dark theme, offline)</strong> — Local Parakeet v2 engine, Right Ctrl shortcut, and rupee formatting</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center" valign="top">
      <a href="docs/screens/win-engine.webp"><img src="docs/screens/win-engine.webp" width="100%" alt="Murmur Desktop Engine and AI settings showing Private mode, Offline only toggle, text style, language picker, and offline model selector"></a><br>
      <sub><strong>Engine &amp; AI</strong> — Private mode, Cloud + Offline vs. Offline only, text style, language, and local models</sub>
    </td>
    <td width="50%" align="center" valign="top">
      <a href="docs/screens/win-settings.webp"><img src="docs/screens/win-settings.webp" width="100%" alt="Murmur Desktop General settings showing Right Ctrl push-to-talk shortcut, hands-free floating bar preview, and microphone test and selector"></a><br>
      <sub><strong>General settings</strong> — Custom push-to-talk hotkey, hands-free bar preview, and microphone test</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center" valign="top">
      <a href="docs/screens/win-dictionary.webp"><img src="docs/screens/win-dictionary.webp" width="100%" alt="Murmur Desktop Dictionary page listing preferred spellings, heard-as corrections, and auto-learned word tags"></a><br>
      <sub><strong>Dictionary</strong> — Preferred spellings, “heard as” fixes, and auto-learned terms</sub>
    </td>
    <td width="50%" align="center" valign="top">
      <a href="docs/screens/win-snippets.webp"><img src="docs/screens/win-snippets.webp" width="100%" alt="Murmur Desktop Snippets screen mapping spoken triggers like my email and sign off to reusable text expansions"></a><br>
      <sub><strong>Snippets</strong> — Spoken triggers expanded into email addresses and multi-line replies</sub>
    </td>
  </tr>
</table>

## How It Works

```mermaid
flowchart LR
    A["Global Hotkey or Bar (hotkey.py)"] --> B["16 kHz Audio Capture (recording.py)"]
    B --> C{"Provider Router (providers.py)"}
    C -->|"Offline / Private / Fallback"| D["Local sherpa-onnx (Parakeet v2 / Nemotron 3.5)"]
    C -->|"Gemini / Gemini Live"| E["Google Gemini (Transcribe 1 / Live WS)"]
    C -->|"Groq Cloud"| F["Groq Whisper v3 or Turbo + LLM Cleanup"]
    D --> G["Post-Processing (pipeline.py)"]
    E --> G
    F --> G
    G --> H["Caret-Aware Paste & Clipboard Restore (inserter.py)"]
```

- **Overlapped decoding & streaming** — For local English (`Parakeet v2`), `dictation.Session` transcribes completed chunks in the background during natural pauses and stitches word boundaries with overlap context. For multilingual offline (`Nemotron 3.5`), `engine.NemotronStream` streams frames live as you speak.
- **Dual-decode hotwords** — When your Dictionary has custom terms, Parakeet runs plain and hotword-steered decodes in parallel (`vocabulary.py`) and accepts a steered swap only when it sounds close to the plain transcript, avoiding false triggers in ordinary speech.
- **Caret-aware spacing & casing** — `spacing.py` reads the character before the caret via Windows UI Automation (or `WM_GETTEXT` on classic Edit controls) so Murmur inserts leading spaces and continues sentences in lowercase naturally.
- **Resilient delivery & memory control** — Failed cloud segments fall back to a compatible local model or are saved in a DPAPI-encrypted retry cache on Home (`retry_cache.py`). Closing the window releases the Qt WebEngine renderer after 5 minutes, and optional **Save memory when idle** unloads the local speech model after 10 minutes without dictating.

## Speech Engines

Configure providers in **Settings → Engine & AI**. API keys are encrypted at rest with Windows DPAPI (`%USERPROFILE%\.murmur\secrets.json`). Existing Groq setups keep their provider until changed. Selecting a cloud engine permits requests to that service; when a cloud engine is active, your audio and custom vocabulary are sent to that provider. Note that Google may use [free-tier data](https://aistudio.google.com/docs/pricing#gemini-transcribe-1) to improve its products.

| Engine / Mode | Models | Best For | Notes |
|---|---|---|---|
| **Offline — Parakeet v2** | [NVIDIA Parakeet TDT 0.6B v2](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2) (`int8`, ~460 MiB) | Fast, private English dictation | Sharpest offline English punctuation, hotword steering, RTF ~0.10 (x64) / ~0.05 (ARM64) |
| **Offline — Nemotron 3.5** | [NVIDIA Nemotron 3.5 ASR Streaming 0.6B](https://huggingface.co/nvidia/nemotron-3.5-asr-streaming-0.6b) (`int8`, ~453 MiB) | Offline Hindi & 40 locales | Streamed live on CPU (~802 MB peak RAM, RTF ~0.23); see [docs/LANGUAGES.md](docs/LANGUAGES.md) |
| **Gemini** | `gemini-transcribe-1` | Smart formatting & multilingual cloud | Smart formatting happens in the transcription call; clips under 1 min usually take 1 request |
| **Gemini Live** | `gemini-transcribe-live-1` | Low-latency streaming cloud | Streams 16 kHz PCM while speaking and inserts the final transcript; falls back to standard Gemini on drop |
| **Groq** | `whisper-large-v3` ↔ `whisper-large-v3-turbo` + `qwen/qwen3.8-27b` / `openai/gpt-oss-20b` | Fast English **Polish** / **Exact** & Voice-Edit | Automatic 429 cooldown failover; cleanup can use app name + up to 120 chars before the cursor |
| **Auto** | Gemini + Groq + Local fallback | Hands-off routing across both clouds | Prefers Gemini for Smart & multilingual, Groq for English Polish or Exact; falls back offline on failure |

### Key behavior details

- **Gemini segmentation & quotas** — Longer recordings on standard Gemini split at pauses after 1 minute, or after 2 minutes of continuous speech. Check [AI Studio](https://aistudio.google.com/rate-limit) for actual project limits; in-app counters track all attempts since startup, including failed requests.
- **Manual vs. Auto vendor pinning** — Manual provider choices stay pinned to one cloud vendor. **Auto** explicitly permits both configured cloud services, including fallback between them and to a compatible installed offline model.
- **Voice-Edit** — Uses highlighted text as input in compatible cloud modes (`Gemini` or `Groq`). If the focused window changes before completion, Murmur offers **Copy** instead of pasting into the wrong app.
- **Text styles** — **Exact** skips rewriting, voice commands, dictionary replacements, and script conversion. Switching off individual formatting toggles (fillers, digits, commands) falls back to local formatting of the raw transcript. **Polish** is specific to Groq.
- **Languages & Hinglish** — Supports **English**, **Hindi**, **Hinglish**, and **Auto**. Hinglish applies experimental local romanization to Hindi words, so spellings can vary. Full multilingual benchmarks live in [docs/LANGUAGES.md](docs/LANGUAGES.md).

## Getting Started

### Windows x64 Installer (Recommended)

> [!NOTE]
> The `v0.4.0` Windows x64 installer is **unsigned**, so Windows SmartScreen may show *"Windows protected your PC"*. Verify the SHA-256 checksum against `SHA256SUMS.txt` before running it, or install from source below if you cannot verify the binary or your organization blocks unsigned executables. No prebuilt native ARM64 installer is attached to `v0.4.0` — ARM64 users should run from source or build natively via [docs/INSTALLER.md](docs/INSTALLER.md).

1. On **Windows 10 (1809+)** or **Windows 11**, download `MurmurSetup-0.4.0.exe` and `SHA256SUMS.txt` from the [v0.4.0 release](https://github.com/rohitsinghcoder/murmur-desktop/releases/tag/v0.4.0).
2. Verify the download hash in PowerShell before running it:

   ```powershell
   Get-FileHash .\MurmurSetup-0.4.0.exe -Algorithm SHA256
   ```

3. Run `MurmurSetup-0.4.0.exe`. It installs per-user (no admin prompt), bundles Python, and downloads & SHA-256 verifies the English Parakeet model (~460 MiB). Allow about **2 GB** of free disk space.
4. Select **Offline** under **Settings → Engine & AI**, open **Try dictation**, hold **Right Ctrl**, say *"Can we meet on Thursday?"*, and release to verify output before dictating into other apps.

### Running from source

Works on both **Windows x64** and **Windows on ARM (native ARM64)**.

**Requirements:**
- Windows 10 or 11 (64-bit, x64 or ARM64)
- [Python](https://www.python.org/downloads/) 3.11–3.13 (**3.12 recommended**)
- ~2 GB free disk space and ~1 GB RAM while running
- Any modern desktop or laptop CPU (on a Ryzen 5 4600H, text appears ~0.2 s after releasing the key, even after 15 s of speech)

**Quick setup:**

1. **Install Python 3.12** from [python.org](https://www.python.org/downloads/) (check **"Add python.exe to PATH"**) or via WinGet:

   ```powershell
   winget install -e --id Python.Python.3.12
   ```

2. **Get Murmur** — clone the repository (or use **Code → Download ZIP** and extract to a permanent folder like `Documents\murmur-desktop`, not `Downloads`, since Murmur runs in place):

   ```powershell
   git clone https://github.com/rohitsinghcoder/murmur-desktop.git
   ```

3. **Run `setup.bat`** (double-click it after reviewing the script; if your device blocks scripts, check your organization's software policy). It:
   - creates an isolated virtual environment in `%USERPROFILE%\.murmur\venv` (per-user only; avoids Windows `MAX_PATH` issues),
   - installs x64 (`requirements.txt`, PySide6) or native ARM64 (`requirements-arm64.txt`, PyQt6) dependencies automatically and fetches the verified Parakeet model (~1 GB total download),
   - adds **Murmur** to your Start menu, optionally creates a Startup shortcut, and launches Murmur.

4. **Start dictating** — wait until the system-tray icon turns from grey to the coloured waveform logo, click into any text field, **hold Right Ctrl, speak, and release**. On first run, Home presents a short checklist (mic check, practice box, and startup toggle).

To update later, run `git pull` (or re-download the ZIP) and run `setup.bat` again.

<details>
<summary><strong>Manual developer setup (x64 &amp; ARM64)</strong></summary>

```powershell
git clone https://github.com/rohitsinghcoder/murmur-desktop.git
cd murmur-desktop
py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements-dev.txt
.\.venv\Scripts\python scripts\fetch_model.py              # Parakeet TDT 0.6B v2 (English, ~460 MB)
.\.venv\Scripts\python scripts\fetch_model.py nemotron-3.5 # Optional: Nemotron 3.5 ASR 0.6B (40 langs, ~453 MB)
.\.venv\Scripts\python -m murmur
```

- `scripts/fetch_model.py` downloads SHA-256 verified models from the [sherpa-onnx `asr-models` release](https://github.com/k2-fsa/sherpa-onnx/releases/tag/asr-models) into `models/` (pass `all` to download both).
- Running with `python` instead of `pythonw` keeps a console open for error output.
- Qt loads through [qtpy](https://github.com/spyder-ide/qtpy): `requirements.txt` installs **PySide6** (x64, including x64 Python emulated on ARM). For **native ARM64 Python**, install `requirements-arm64.txt` instead (**PyQt6**, since PySide6 does not ship Qt WebEngine binaries for `win_arm64`). If both bindings are installed in the same environment, `qtpy` selects PyQt6 unless `QT_API=pyside6` is set.

</details>

## Using Murmur

### Floating dictation bar

<p align="center">
  <a href="docs/screens/win-pill.webp">
    <img src="docs/screens/win-pill.webp" width="380" alt="Murmur floating hands-free dictation bar showing cancel button, live 9-bar voice level meter, elapsed timer, and red stop button">
  </a>
  <br>
  <sub><strong>Floating bar (hands-free mode)</strong> — Cancel, live 9-bar voice meter, elapsed timer, and finish button. Glows violet in Voice-Edit mode and hides automatically over fullscreen video or games.</sub>
</p>

The floating pill sits at the bottom of the screen without stealing window focus: it expands into a dark pill with live audio bars while listening, shimmers while finalizing, shows a checkmark once inserted, and collapses back to rest. Hover for a hint, click it to start hands-free dictation, or disable **Show the bar when idle** in Settings if you only want it visible while speaking.

### Controls & shortcuts

| Action | Result |
|---|---|
| Hold **Right Ctrl**, speak, release | Transcribes and pastes into the focused app |
| Double-tap **Right Ctrl** | Hands-free mode — keep talking without holding; tap once more to finish |
| Click the floating bar | Starts hands-free mode; click **■** to finish or **✕** to cancel |
| Press **Esc** while listening | Cancels immediately; nothing is inserted |
| **Right Ctrl** + another key | Passes through as a normal shortcut; dictation is cancelled |
| Say `"new line"` / `"new paragraph"` | Inserts a line break or a blank line (when voice commands are enabled) |

### Window navigation & system tray

Open the window from the Start menu or by clicking the tray icon. Closing the window keeps Murmur running in the tray; quit from the tray menu. Right-click the tray icon for **Paste last dictation**, **Copy last dictation**, **Recent** dictations, **Pause Murmur**, and **Quit Murmur**. The sidebar lets you pause/resume, jump straight to active engine settings, and toggle **Light**, **Dark**, or **System** themes.

- **Home (`Ctrl+1`)** — Shortcut summary, WPM/words/time-saved/streak stats, **Try dictation** practice mode (never saved to history), `Ctrl+F` search, app filter, one-click copy (`Enter` on a focused row), right-click word correction, `⋯` delete, and `Ctrl+Z` undo.
- **Dictionary (`Ctrl+2`)** — Preferred spellings for names and technical terms plus comma-separated **Heard as** misrecognitions. **Learn from my fixes** detects manual corrections after dictation and tags them as `Learned`.
- **Settings (`Ctrl+3`)** — Organized into **General** (shortcut, microphone, startup, **Reduce offline CPU use**, **Save memory when idle**), **Engine & AI** (Private mode, provider, text style, language, local models), **Formatting** (fillers, digits, voice commands), and **Appearance & history** (theme, floating bar, retention, export, clear). Turning on **Reduce offline CPU use** runs local recognition on 2 threads instead of 4 starting on the next model load (quit from the tray and reopen to apply right away).
- **About (`Ctrl+4`)** — Active model details, local speed test (with real release-to-delivery timing), and direct links to your data folder and log.
- **Snippets (`Ctrl+5`)** — Spoken phrase expansions, including multi-line templates. Multi-word triggers expand mid-sentence; single-word triggers expand when spoken on their own.

## Privacy & Security

- **Private mode** — Disables cloud dictation, cursor text context, auto-learning, new history entries, and disk recovery files for new dictations (earlier history and recovery files remain untouched).
- **Encrypted keys & recovery files** — Gemini and Groq API keys are encrypted with Windows DPAPI in `%USERPROFILE%\.murmur\secrets.json` (never stored in `settings.json`, never logged, and never exposed in plaintext to the web view). With history enabled, failed cloud recordings and partial results are saved encrypted via Windows DPAPI so you can recover them with one click on Home using your currently selected engine; disabling history also prevents new retry files.
- **Local data & clean logs** — History, crash-safe settings (`settings.json` + `.bak`), and the rotating log (`murmur.log`) stay strictly in `%USERPROFILE%\.murmur`. Dictated text and keystrokes are never written to `murmur.log`.
- **Password & clipboard hygiene** — Password fields are never read for cursor context or Voice-Edit. Pasting restores your previous clipboard contents (text, formatting, images, files) and marks Murmur's temporary clipboard write to stay out of **Win+V** history.
- **Local fix learning** — When enabled on the Dictionary page, Murmur reads text around a paste locally for two minutes to detect corrections; nothing leaves your PC for this check.
- **Keyboard hook & antivirus note** — Murmur uses a standard Windows low-level keyboard hook (`WH_KEYBOARD_LL`) that only reacts to your configured hotkey and `Esc`. It does not record typing and does not clash with `Ctrl+Win` tools such as Wispr Flow. Some antivirus tools flag low-level keyboard hooks or unsigned PyInstaller binaries; in **Offline** or **Private mode**, zero audio or text leaves your PC.

## Troubleshooting

| Problem | Fix |
|---|---|
| Nothing happens when holding Right Ctrl | Check that the tray icon shows the coloured logo (grey means the model is loading, or Murmur is paused — resume from the tray menu). If your keyboard lacks Right Ctrl, pick another shortcut in **Settings → General**. |
| Pill reports microphone unavailable or silent | In **Windows Settings → Privacy & security → Microphone**, enable **Microphone access** and **Let desktop apps access your microphone**. If you have multiple mics, select the right one in **Settings → General**. |
| Words come out wrong | Speak at a normal pace close to the mic; laptop mics in noisy rooms struggle. Add tricky names and jargon on the **Dictionary** page with **Heard as** entries. |
| Text doesn't appear in one specific app | Some apps block paste, and Windows UIPI prevents non-elevated apps from typing into apps run as administrator. Murmur copies the text instead; it's also saved in History and the tray's **Copy last dictation**. |
| `setup.bat` fails installing packages | Install Python 3.12 (`winget install -e --id Python.Python.3.12`), delete `%USERPROFILE%\.murmur\venv`, and re-run `setup.bat`. |
| Need diagnostic logs | Open **About → Open log**, or inspect `%USERPROFILE%\.murmur\murmur.log`. |

## Uninstall

Quit Murmur from the system tray first.

- **Installer build:** Open **Windows Settings → Apps → Murmur → Uninstall** and choose whether to keep your history, settings, and downloaded models.
- **Source install:** Double-click `uninstall.bat` to remove Start menu and Startup shortcuts. Only delete `%USERPROFILE%\.murmur` if you also want to erase your virtual environment, settings, models, and dictation history.

## Development & Testing

```powershell
python -m ruff check .            # Lint
python -m pytest -q               # Unit & integration test suite (simulated audio/providers)
python -m murmur.selftest         # Off-screen end-to-end check (model, UIA, sounds, window, pill)
python -m murmur.console          # Interactive terminal dictation test (Enter to start/stop)
python bench.py [file.wav] [-t 4 6]
```

- **Provider & latency benchmarks** — Run `python scripts/bench_providers.py` locally on the bundled English sample. Add `--cloud` to benchmark configured Gemini/Groq providers for release latency and WER, or pass `--clip sample.wav --reference sample.txt` with a custom mono 16 kHz WAV. Benchmarks exclude Windows paste insertion; **About** shows end-to-end release-to-delivery latency.
- **Windows x64 & ARM64 installer builds** — Built with PyInstaller + Inno Setup via `scripts/build_installer.py`; see [docs/INSTALLER.md](docs/INSTALLER.md) for architecture details, trimming decisions, and silent-install verification.
- **Asset scripts** — `scripts/make_icon.py`, `scripts/fetch_icons.py`, and `scripts/make_sounds.py` regenerate app icons, Phosphor UI icons, and start/stop audio cues.

<details>
<summary><strong>Project layout (<code>murmur/</code> modules)</strong></summary>

| Module | Responsibility |
|---|---|
| `murmur/providers.py` | Routes provider choices (`gemini`, `live`, `groq`, `auto`), merges segments, and handles fallback |
| `murmur/gemini.py` | Google Gemini Transcribe 1 (`gemini-transcribe-1`) and streaming Live (`gemini-transcribe-live-1`) client |
| `murmur/groq_client.py` | Groq Whisper v3/Turbo STT, Qwen/GPT-OSS cleanup, Voice-Edit, 429 cooldowns, and quota tracking |
| `murmur/engine.py` | Loads local NVIDIA Parakeet TDT 0.6B v2 or Nemotron 3.5 ASR 0.6B via `sherpa-onnx` |
| `murmur/recording.py`, `dictation.py` | Shared mic loop, per-press release/cancel state, progressive chunking, and ordered delivery |
| `murmur/audio.py`, `audio_encode.py` | Framing/levels, RMS silence trimming, quiet-voice normalization, and WAV/MP3 encoding |
| `murmur/model_download.py`, `retry_cache.py` | SHA-256 verified offline model downloads and DPAPI-encrypted failed-recording recovery |
| `murmur/secrets.py` | Windows DPAPI-encrypted API key storage (`%USERPROFILE%\.murmur\secrets.json`) |
| `murmur/hotkey.py` | System-wide hold-to-talk & hands-free hotkey via `WH_KEYBOARD_LL` keyboard hook |
| `murmur/inserter.py` | Clipboard-preserving paste, Win+V history exclusion, and elevated-window fallback |
| `murmur/pill.py` | Spring-animated floating bar (resting, recording, Voice-Edit, hands-free, processing, done) |
| `murmur/pipeline.py`, `indic.py` | Post-transcription pipeline, Indian rupees/dates, and experimental Hinglish romanization |
| `murmur/vocabulary.py`, `fixes.py`, `learn.py`, `spell.py` | Dual-decode offline hotwords and local correction learning using Windows spell check |
| `murmur/repeats.py`, `casing.py`, `spacing.py` | Stutter removal, sentence casing, and UIA/`WM_GETTEXT` caret-aware spacing |
| `murmur/cleanup.py`, `numbers.py` | Filler-word cleanup and number formatting (ported in parity with Murmur for Android) |
| `murmur/replace.py`, `commands.py` | Dictionary replacements, spoken snippets, and `"new line"` / `"new paragraph"` commands |
| `murmur/history.py`, `settings.py`, `logfile.py` | Dictation history, crash-safe settings (`fsync` + `.bak`), and rotating log in `%USERPROFILE%\.murmur` |
| `murmur/mics.py`, `sounds.py`, `startup.py` | Microphone enumeration/level meter, audio cues, and COM Startup shortcut management |
| `murmur/ui/` | HTML/CSS/JS UI (`ui/web`) inside Qt WebEngine (`window.py`), custom frameless titlebar (`frame.py`), and branding (`style.py`) |
| `murmur/console.py`, `selftest.py`, `__main__.py` | Terminal tester, off-screen self-test harness, and single-instance system-tray entry point |

</details>

## License & Credits

Murmur Desktop is licensed under the [MIT License](LICENSE). Packaged x64 installers bundle PySide6 (LGPL), while native Windows on ARM64 builds bundle PyQt6 (GPL); see [docs/INSTALLER.md](docs/INSTALLER.md) for packaging and licensing details.

- **Offline speech models:** [NVIDIA Parakeet TDT 0.6B v2](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2) and [NVIDIA Nemotron 3.5 ASR Streaming 0.6B](https://huggingface.co/nvidia/nemotron-3.5-asr-streaming-0.6b), executed with [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) (Apache-2.0)
- **Typeface:** [Geist and Geist Mono](https://github.com/vercel/geist-font) (SIL Open Font License — see [`murmur/ui/web/fonts/OFL.txt`](murmur/ui/web/fonts/OFL.txt))
- **Icons:** [Phosphor Icons](https://phosphoricons.com) (MIT)
- **UI toolkit:** [Qt](https://www.qt.io) via [PySide6](https://doc.qt.io/qtforpython-6/) (LGPL) on x64 and [PyQt6](https://www.riverbankcomputing.com/software/pyqt/) (GPL) on Windows on ARM, bridged with [qtpy](https://github.com/spyder-ide/qtpy) (MIT)
