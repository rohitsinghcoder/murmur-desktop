# Murmur Desktop

Fast AI voice typing for Windows (x64 & ARM64) with automatic offline fallback. Hold **Right Ctrl**,
speak, let go, and clean, punctuated text is typed straight into whatever app you're in.

Windows companion to [Murmur for Android](https://github.com/rohitsinghcoder/Murmur).

**[Download for Windows x64](https://github.com/rohitsinghcoder/murmur-desktop/releases/tag/v0.4.0)** · [Watch the interface tour](https://github.com/rohitsinghcoder/murmur-desktop/releases/download/v0.4.0/Murmur-Desktop-Tour.mp4) · [Report a bug](https://github.com/rohitsinghcoder/murmur-desktop/issues/new/choose) · [Contribute](CONTRIBUTING.md)

<p align="center">
  <a href="docs/screens/cover.webp">
    <img src="docs/screens/cover.webp" width="720" alt="Murmur Desktop on Windows showing the dark home screen and floating voice-level dictation bar">
  </a>
</p>

The floating bar shows the input level, elapsed time, cancel button and stop button. These previews and the [interface tour](https://github.com/rohitsinghcoder/murmur-desktop/releases/download/v0.4.0/Murmur-Desktop-Tour.mp4) use sample audio levels and dictation history. The tour walks through practice mode, dictionary entries, snippets and engine settings.

<table>
  <tr>
    <td align="center" valign="top" width="50%">
      <a href="docs/screens/win-home.webp"><img src="docs/screens/win-home.webp" width="360" alt="Murmur Desktop light theme home screen with sample dictation history, speaking stats, search, and app filter"></a><br>
      <sub><strong>Home (light)</strong> — Sample history, speaking stats, search, and app filter</sub>
    </td>
    <td align="center" valign="top" width="50%">
      <a href="docs/murmur-home.png"><img src="docs/murmur-home.png" width="360" alt="Murmur Desktop dark theme home screen running Parakeet v2 offline with Right Ctrl shortcut and sample history"></a><br>
      <sub><strong>Home (dark, offline)</strong> — Local Parakeet v2 engine, Right Ctrl shortcut, and sample history</sub>
    </td>
  </tr>
  <tr>
    <td align="center" valign="top" width="50%">
      <a href="docs/screens/win-engine.webp"><img src="docs/screens/win-engine.webp" width="360" alt="Murmur Desktop Engine and AI settings showing Private mode, Offline only toggle, text style, language, and local models"></a><br>
      <sub><strong>Engine &amp; AI</strong> — Private mode, offline-only toggle, language, and local models</sub>
    </td>
    <td align="center" valign="top" width="50%">
      <a href="docs/screens/win-settings.webp"><img src="docs/screens/win-settings.webp" width="360" alt="Murmur Desktop General settings showing Right Ctrl push-to-talk shortcut, hands-free floating bar preview, and microphone selector"></a><br>
      <sub><strong>General settings</strong> — Push-to-talk shortcut, hands-free bar, and microphone</sub>
    </td>
  </tr>
  <tr>
    <td align="center" valign="top" width="50%">
      <a href="docs/screens/win-dictionary.webp"><img src="docs/screens/win-dictionary.webp" width="360" alt="Murmur Desktop Custom dictionary listing preferred spellings, heard-as corrections, and learned words"></a><br>
      <sub><strong>Custom dictionary</strong> — Preferred spellings, “heard as” fixes, and auto-learned terms</sub>
    </td>
    <td align="center" valign="top" width="50%">
      <a href="docs/screens/win-snippets.webp"><img src="docs/screens/win-snippets.webp" width="360" alt="Murmur Desktop Snippets screen mapping spoken triggers to reusable text expansions"></a><br>
      <sub><strong>Voice shortcuts</strong> — Spoken snippet triggers that expand into reusable text</sub>
    </td>
  </tr>
</table>

[View Murmur Desktop in the portfolio ↗](https://rohit-singh-dev.vercel.app/#project/murmur-desktop)

### Start with offline dictation

1. On Windows 10 (1809+) or 11, download `MurmurSetup-0.4.0.exe` and `SHA256SUMS.txt` from the release. The installer is unsigned. Compare `Get-FileHash .\MurmurSetup-0.4.0.exe` in PowerShell with the published SHA-256 before running it. If you cannot verify the file, use the source instructions below.
2. Setup installs for your Windows account and downloads the English Parakeet model (about 460 MiB). Allow about 2 GB of free space. Python comes with the installer.
3. Choose **Offline** under **Settings → Engine & AI**. Open **Try dictation**, hold **Right Ctrl**, say “Can we meet on Thursday?” and release. Check the text before trying it in another app.

## Speech engines

Select a provider in **Settings → Engine & AI**. Store credentials there using Windows encryption.
Existing Groq setups keep their provider unless changed. Choosing a provider permits requests to
that service. When using a cloud engine, your audio and vocabulary are sent to that provider.
Google may use [free-tier data](https://aistudio.google.com/docs/pricing#gemini-transcribe-1)
to improve its products.

- **Gemini** uses `gemini-transcribe-1` for recorded speech. Smart formatting happens in
  the transcription request. Clips under one minute normally need one request. Longer recordings
  split at pauses after a minute, or after two minutes of continuous speech. Check
  [AI Studio](https://aistudio.google.com/rate-limit) for actual project limits. In-app counts
  track attempts since startup, including failed requests.
- **Gemini Live** streams 16 kHz PCM while speaking and inserts only the final transcript. If the
  service is busy or the connection drops, the app tries standard Gemini for the affected section.
- **Groq** offers Whisper v3 and Turbo, with Qwen or GPT-OSS cleanup. Its cleanup can use the
  application name and up to 120 characters before your cursor.
- **Auto** permits both cloud services, including fallback. It prefers Gemini for Smart and
  multilingual dictation and Groq for English Polish or Exact. Manual choices stay with one
  vendor. If cloud transcription fails, a compatible installed model can recover affected audio.
- **Voice edits** use the highlighted text as input in compatible cloud modes. If the destination
  changes, Murmur offers Copy instead of automatically pasting into a different window.
- **Exact** skips rewriting, commands, replacements and script conversion. Switching individual
  formatting rules off uses local formatting of the raw transcript. Polish is specific to Groq.
- **Hinglish** applies experimental local romanization to Hindi words. Spellings can vary.
- **Private mode** disables cloud dictation, text context, learning, new history and disk recovery.
  It leaves earlier history and recovery files intact. With history enabled, failed cloud
  recordings can be recovered on Home. The pending audio and partial results use Windows DPAPI.
  Retry uses your currently selected engine. Disabling history also prevents new retry files.
- **Offline models** Runs [NVIDIA Parakeet TDT 0.6B v2](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2)
    (English, fastest & sharpest punctuation) and [NVIDIA Nemotron 3.5 ASR Streaming 0.6B](https://huggingface.co/nvidia/nemotron-3.5-asr-streaming-0.6b)
    (40 languages including Hindi & English) through [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) on your CPU.
- **Encrypted API key storage:** Your Groq and Gemini API keys are encrypted at rest using Windows DPAPI
  (`%USERPROFILE%\.murmur\secrets.json`), and password fields are never read.
- Hold-to-talk from any app; double-tap Right Ctrl for hands-free, Esc to cancel
- A small bar at the bottom of the screen shows your voice while you speak (and glows violet in Voice-Edit mode)
- Dictionary & Snippets: names, jargon, and auto-learning from fixes you make right after dictation — fed into Whisper prompt biasing, AI cleanup context, and offline hotwords
- Your clipboard is put back after pasting, and dictations stay out of Win+V history
- Searchable History grouped by day with app filter, engine source tags, and time-saved stats
- Light and dark themes; English, Hindi, Hinglish and automatic language detection

## Running from source

- Windows 10 or 11, 64-bit
- [Python](https://www.python.org/downloads/) 3.11 or newer (3.12 recommended)
- About 2 GB of free disk space, and ~1 GB of RAM while Murmur runs
- Any laptop or desktop CPU from the last several years. On a Ryzen 5 4600H, the text appears
  within about 0.2 s of letting go, even after 15 seconds of talking.

### Install from source

**1. Install Python** if you don't have it. Either download Python 3.12 from
[python.org](https://www.python.org/downloads/) and tick **"Add python.exe to PATH"** in the
installer, or open a terminal and run:

```bash
winget install -e --id Python.Python.3.12
```

**2. Get Murmur.** Either clone it:

```bash
git clone https://github.com/rohitsinghcoder/murmur-desktop.git
```

or, without git, click the green **Code** button at the top of this page → **Download ZIP**,
and unzip it somewhere permanent (like `Documents\murmur-desktop`), not your Downloads folder:
Murmur runs from where you put it.

**3. Double-click `setup.bat`** in the folder. It:

- creates a private Python environment for Murmur in `%USERPROFILE%\.murmur` (just for your user; nothing is installed system-wide),
- installs the packages and downloads the speech model (about 1 GB in total),
- adds **Murmur** to your Start menu, and asks whether to start it with Windows,
- starts Murmur.

Review the scripts before running them. If your device blocks installation, check your organization's software policy.

**4. Use it.** When the Murmur icon in the system tray (bottom-right, maybe under the **^**
arrow) turns from grey to the coloured logo, the speech model is ready. Click into any text box,
**hold Right Ctrl, speak, and let go**. The first time, Home shows a short checklist: a mic
check, a box to try the shortcut in, and whether to start with Windows.

Next time, start Murmur from the Start menu. To update later: `git pull` (or download the ZIP
again), then run `setup.bat` again.

<details>
<summary>Manual setup (for developers)</summary>

```bash
git clone https://github.com/rohitsinghcoder/murmur-desktop.git
cd murmur-desktop
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python scripts\fetch_model.py              # Parakeet TDT 0.6B v2 (English)
.venv\Scripts\python scripts\fetch_model.py nemotron-3.5 # Optional: Nemotron 3.5 ASR 0.6B (40 langs)
.venv\Scripts\python -m murmur
```

`fetch_model.py` downloads the
[Parakeet TDT 0.6B v2, int8](https://github.com/k2-fsa/sherpa-onnx/releases/tag/asr-models)
model (~460 MB) into `models/`. Running with `python` instead of `pythonw` keeps a console
open, which shows any errors.

Qt comes through [qtpy](https://github.com/spyder-ide/qtpy): `requirements.txt` installs PySide6.
With native ARM64 Python (Windows on ARM), install `requirements-arm64.txt` instead: it has PyQt6,
as PySide6 has no Qt WebEngine for ARM64. x64 Python on an ARM PC uses `requirements.txt`. If both
bindings are installed, qtpy takes PyQt6; set `QT_API=pyside6` to use PySide6.

</details>

## Using it

| Do this | What happens |
|---|---|
| Hold Right Ctrl, speak, release | Text is pasted into the focused app |
| Double-tap Right Ctrl | Hands-free: keep talking without holding; tap once more to finish |
| Click the little bar at the bottom of the screen | Hands-free too; click ■ to finish or ✕ to cancel |
| Esc while listening | Cancel, nothing is typed |
| Right Ctrl + another key | Works as a normal shortcut; dictation is cancelled |
| Say "new line" or "new paragraph" | A line break, or a blank line, in the text |

The bar at the bottom of the screen shows what Murmur is doing: it grows into a black pill with
bars that move with your voice, shimmers while it finishes, and shrinks back when your text is in.
Hover it for a hint, or click it to start dictating hands-free. It steps aside while a
fullscreen video or game is in front; if you'd rather never see it while you're not dictating,
turn off **Show the bar when idle** in Settings.

Right-click the tray icon for **Paste last dictation** (into the app you were in), **Copy last
dictation**, your **Recent** dictations, **Pause Murmur** (the shortcut and the bar stop
dictating until you resume), and **Quit Murmur**.

Open Murmur from the Start menu or click its tray icon. Use the sidebar to pause or resume
dictation, open the active engine’s settings, and switch between Light, Dark and System.
System follows your Windows appearance.

- **Home (Ctrl+1)** shows your shortcut, speaking speed, words dictated, estimated time saved
  and daily streak. Choose **Try dictation** to practice without saving to history.
  Search saved dictations with Ctrl+F or filter by app. Use the copy button or press Enter
  on a focused row to copy the whole dictation. Right-click a word to correct it, or use
  the ⋯ menu to delete a dictation. Ctrl+Z undoes a recent deletion.
- **Dictionary (Ctrl+2)** stores preferred spellings of names and technical terms. Enter
  misheard versions under **Heard as** to have Murmur correct them. **Learn from my fixes**
  adds words you correct after dictating and marks them as learned.
- **Snippets (Ctrl+5)** expands spoken phrases into text, including multiple lines.
  Triggers with two or more words work mid-sentence. Say single-word triggers on their own.
- **Settings (Ctrl+3)** groups the shortcut, microphone and startup options under **General**.
  Turn on **Reduce offline CPU use** to run each local recognition pass with two threads
  instead of four. Results can take longer. The change applies on the next model load.
  To apply it right away, quit Murmur from the tray and reopen it.
  Choose cloud or local transcription, language and cleanup in **Engine & AI**. Manage
  fillers, digits and commands in **Formatting**. **Appearance & history** controls the theme,
  floating bar, history retention, export and deletion.
- **About (Ctrl+4)** shows model details, a speed test and links to your data folder and log.

Closing the window keeps Murmur running in the tray. Quit from the tray icon's menu. History,
settings and the log (`murmur.log`, which never includes what you said) are stored only on your
PC, in `%USERPROFILE%\.murmur`.

## Other tools

Run `python scripts/bench_providers.py` for the bundled English sample. Add `--cloud` to
send the sample to configured cloud engines and compare release latency and word error rates.
Optional `--clip sample.wav --reference sample.txt` uses a custom mono 16 kHz recording.
The benchmark excludes Windows insertion. About shows the actual release-to-delivery time.

- `python -m murmur.console`: try dictation in the terminal (Enter to start and stop)
- `python bench.py [file.wav] [-t 4 6]`: how fast the model runs on your machine
- `python -m pytest`: tests for the text cleanup, words, snippets, voice commands, learning from
  fixes, history, the hotkey and the dictation's piece-by-piece transcription
- `python -m murmur.selftest`: starts the real app off-screen and checks the model, the window
  and the bar (also run on installer builds)

## Good to know

- **Text is pasted, not typed.** Murmur briefly puts the text on the clipboard, presses Ctrl+V
  and then puts back everything you had copied: text, formatting, images, files. Its own text
  stays out of Win+V clipboard history.
- **Another dictation app using Ctrl+Win** (like Wispr Flow) doesn't clash; Murmur only uses
  its own shortcut.
- **Your antivirus might ask about it.** Murmur watches for its shortcut with a system-wide
  keyboard hook, which some antivirus tools flag. It only reacts to the shortcut and Esc, and
  nothing you type is recorded. Audio is only sent over the network when a cloud provider (Gemini
  or Groq) is active; in **Offline** or **Private mode**, nothing leaves your PC.
- **Learning from your fixes** reads the text around a dictation for two minutes after pasting
  it, on your PC only, to spot a word you correct. Turn it off on the Dictionary page.

## Troubleshooting

| Problem | Fix |
|---|---|
| Nothing happens when I hold Right Ctrl | Check the tray icon shows the coloured logo (grey means the model is still loading, or Murmur is paused: resume it from the tray menu). Some keyboards have no Right Ctrl; pick another shortcut in Settings. |
| The pill says the microphone is unavailable or silent | Windows Settings → Privacy & security → Microphone: turn on **Microphone access** and **Let desktop apps access your microphone**. With more than one mic, pick the right one in Murmur's Settings. |
| Words come out wrong | Speak at a normal pace, close to the mic; built-in laptop mics in a noisy room struggle. For names and jargon it gets wrong, add them on the Dictionary page (and what it writes instead as "heard as"). |
| Text doesn't appear in one particular app | Some apps block pasting, and apps run as administrator can't be typed into (Murmur copies the text instead). It's still in your history, and in the tray menu under **Copy last dictation**. |
| `setup.bat` says packages failed | Install Python 3.12, delete `%USERPROFILE%\.murmur\venv`, run `setup.bat` again. |
| I want to see errors | About → **Open log**, or open `%USERPROFILE%\.murmur\murmur.log`. |

## Uninstall

Quit Murmur from the tray icon. For an installer build, use **Windows Settings → Apps → Murmur → Uninstall**.
Choose whether to keep your history, settings and models when prompted.
For a source installation, double-click `uninstall.bat` to remove the shortcuts. Only remove
`%USERPROFILE%\.murmur` if you also want to erase your settings, models and dictation history.

## Project layout

Everything is in `murmur/`:

| File | What it does |
|---|---|
| `providers.py` | Routes explicit provider choices (`gemini`, `live`, `groq`, `auto`), merges segments and handles fallback |
| `gemini.py` | Google Gemini Transcribe 1 (`gemini-transcribe-1`) and streaming Live (`gemini-transcribe-live-1`) client |
| `groq_client.py` | Groq Whisper v3/Turbo STT, Qwen/GPT-OSS cleanup, Voice-Edit, 429 cooldowns and quota tracking |
| `engine.py` | Loads local NVIDIA Parakeet TDT 0.6B v2 or Nemotron 3.5 ASR 0.6B models via sherpa-onnx |
| `recording.py`, `dictation.py` | Shared microphone loop, per-press release/cancellation, progressive chunking and ordered delivery |
| `audio.py`, `audio_encode.py` | Audio framing/levels, silence trimming, normalization and WAV/MP3 encoding |
| `model_download.py`, `retry_cache.py` | SHA-256 verified offline model downloads and DPAPI-encrypted failed-recording recovery |
| `secrets.py` | Windows DPAPI-encrypted API key storage (`~/.murmur/secrets.json`) |
| `hotkey.py` | Global hold-to-talk hotkey (any key or combo) via a low-level keyboard hook |
| `inserter.py` | Pastes into the focused app and restores the clipboard |
| `pill.py` | The floating bar: resting, recording, Voice-Edit, hands-free and processing states |
| `pipeline.py`, `indic.py` | Post-transcription pipeline, Indian rupees/dates and experimental Hinglish romanization |
| `vocabulary.py`, `fixes.py`, `learn.py`, `spell.py` | Words listened for while decoding; learning the words you correct |
| `repeats.py`, `casing.py`, `spacing.py` | Stutters, sentence casing and caret-aware spacing |
| `cleanup.py`, `numbers.py` | Filler-word removal and number formatting (ports of the Android app's) |
| `replace.py`, `commands.py` | Dictionary and snippets; "new line" and "new paragraph" |
| `history.py`, `settings.py`, `logfile.py` | Dictation history, crash-safe settings and rotating log in `~/.murmur` |
| `mics.py`, `sounds.py`, `startup.py` | Microphone list and level meter; start and stop sounds; the Startup-folder shortcut |
| `ui/` | The window: an HTML interface (`ui/web`) in a Qt WebEngine view (`window.py`), custom frame (`frame.py`) and logo (`style.py`) |
| `console.py`, `selftest.py`, `__main__.py` | Terminal tester, off-screen self-test harness and tray app entry point |

`setup.bat`, `uninstall.bat` and `scripts/` handle installing, model downloads, shortcuts,
provider benchmarking (`scripts/bench_providers.py`) and Windows x64/ARM64 installer builds
(`scripts/build_installer.py`, see [docs/INSTALLER.md](docs/INSTALLER.md)). `scripts/make_icon.py`,
`scripts/fetch_icons.py` and `scripts/make_sounds.py` regenerate the app icon, the interface icons
and the start and stop sounds.

## Credits

- Offline speech models: [NVIDIA Parakeet TDT 0.6B v2](https://huggingface.co/nvidia/parakeet-tdt-0.6b-v2)
  and [NVIDIA Nemotron 3.5 ASR Streaming 0.6B](https://huggingface.co/nvidia/nemotron-3.5-asr-streaming-0.6b),
  run with [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx) (Apache-2.0)
- Typeface: [Geist and Geist Mono](https://github.com/vercel/geist-font) (SIL Open Font License,
  see `murmur/ui/web/fonts/OFL.txt`)
- Icons: [Phosphor Icons](https://phosphoricons.com) (MIT)
- UI toolkit: [Qt](https://www.qt.io) through [PySide6](https://doc.qt.io/qtforpython-6/) (LGPL),
  or [PyQt6](https://www.riverbankcomputing.com/software/pyqt/) (GPL) on Windows on ARM, via
  [qtpy](https://github.com/spyder-ide/qtpy) (MIT)
