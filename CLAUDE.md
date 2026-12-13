# Murmur Desktop

Hybrid AI + private on-device voice typing for Windows (x64 & ARM64): Gemini (`gemini-transcribe-1`
& streaming `gemini-transcribe-live-1`), Groq (`whisper-large-v3` ↔ `whisper-large-v3-turbo` +
`qwen/qwen3.8-27b` / `openai/gpt-oss-20b` cleanup + Voice-Edit), and automatic on-device fallback
or Private offline mode via NVIDIA Parakeet TDT 0.6B v2 or NVIDIA Nemotron 3.5 ASR 0.6B.
Windows companion to the Android app at github.com/rohitsinghcoder/Murmur; keep behaviour in parity
with its Kotlin sources.

## Run
- `.venv\Scripts\python -m murmur`: tray app. `python -m murmur.console`: terminal test.
- `python bench.py`: the model's raw speed. `python scripts/bench_latency.py`: the wait users
  get (release to text, Session fed in real time); before Oct 2026 changes vs after: short
  480 -> 323 ms, 22 s 726 -> 592 ms, 22 s with a 2 s pause before release 1098 -> 201 ms.
- `python -m pytest`: tests (`requirements-dev.txt`; CI runs
  3.11-3.13). `python -m murmur.selftest`: the real App with stand-in hook/tray, off-screen (safe
  beside a running Murmur); checks model, transcription, UIA, spell checker, sounds, window.
- Model is not in git: `scripts/fetch_model.py` downloads it into `models/` (SHA-256 checked,
  same hash as `installer/murmur.iss`). Installer: `scripts/build_installer.py`, docs/INSTALLER.md.
- Only one instance runs; quit from the tray before relaunching a changed version.
- UI check without a screen: show the window off-screen and `view.grab()` it (works for
  WebEngine too), pointing `history.DIR/FILE` at a temp dir with sample entries.

## Current speech architecture

- `recording.py` owns per-press release and cancellation plus the shared microphone loop.
  `dictation.py` orchestrates delivery in start order. `providers.py` routes explicit choices,
  merges segments and retries failed ranges. `gemini.py` implements Google REST and Live.
- `private_mode` bypasses cloud, cursor text, learning, recording recovery and history for new
  dictations. `cleanup_style=exact` returns the recognizer output. `indic.py` handles rupees,
  dates and optional Hinglish. Check the original destination before sending input.
- Run `scripts/bench_providers.py` locally. Only use `--cloud` for recordings intended for upload.

## Speech models & Hybrid Cloud
- **Hybrid Cloud (`engine_mode="hybrid"`, `provider` in `gemini` / `live` / `groq` / `auto`; existing Groq configs keep `groq`):**
  - Instant 0 ms Ready (no local model loaded at startup; local model loads on demand for offline
    fallback or speed tests). TLS pre-warming on dictation start (`groq_client.py`).
  - **Gemini (`gemini.py`):** `gemini-transcribe-1` (REST, Smart formatting in request) and
    `gemini-transcribe-live-1` (16 kHz PCM WebSocket streaming with fallback to standard Gemini).
  - **Groq (`groq_client.py`):** `whisper-large-v3` ↔ `whisper-large-v3-turbo` with per-model 429 cooldown caching,
    live remaining quota tracking, RMS silence trimming & quiet-voice normalization, WAV (<= 8 s)
    or in-memory MP3 (> 8 s) via `soundfile` (`audio_encode.py`), progressive chunking (>18 s /
    >30 s), and Whisper hallucination guards.
  - Smart AI cleanup (Groq): `qwen/qwen3.8-27b` (`reasoning_effort="none"`) ↔ `openai/gpt-oss-20b`
    (`reasoning_effort="low"`, `include_reasoning=false`), styles `smart` / `polish` / `exact`,
    per-app tone adaptation (`auto_adapt_tone`), cursor context (120 chars before caret, never
    passwords), and Words/dictionary context.
  - In-place Voice-Edit: when text is highlighted in any non-password field (`spacing.CaretReader.start_context`),
    the pill glows violet (`pill.set_voice_edit(True)`), sends `<selected_text>` + spoken
    `<instruction>` to compatible cloud modes (`gemini` or `groq_client.apply_voice_edit`), and
    pastes directly over the selection (or offers Copy if the target window changed).
  - Automatic offline fallback on network/API failure + failed-recording recovery cache
    (`retry_cache.py`: `~/.murmur/last_failed-*.dpapi`, 1-click Retry on Home).
  - Encrypted API key storage (`secrets.py`): Windows DPAPI (`CryptProtectData`) in
    `~/.murmur/secrets.json` (never in `settings.json`, never logged, never returned in plaintext
    to the web page).
- **Local models (offline-only mode & automatic fallback):**
  - **NVIDIA Parakeet TDT 0.6B v2 int8** (default for English): offline transducer via sherpa-onnx
    1.13.8 on CPU, 4 threads, feat_dim 128, model_type nemo_transducer, modified_beam_search
    (hotwords need it). RTF ~0.10 on Ryzen 5 4600H and ~0.05 native on Snapdragon X (~0.15 emulated).
  - **NVIDIA Nemotron 3.5 ASR Streaming 0.6B (1120 ms, int8)** (`offline_model="nemotron"` or
    `"auto"` for Hindi / Auto-detect): 40 languages incl. English & Hindi, streamed live while
    talking (`engine.NemotronStream`), ~802 MB peak RAM, RTF ~0.23. Fetched via
    `scripts/fetch_model.py nemotron-3.5` or in Settings (`model_download.py`).
  - Note: NVIDIA Nemotron 3.5 Transcribe 30B-A4B (SALM, ~34B total) needs ~21 GB (`IQ4_NL`) or
    ~15.6+ GB (`Q2_0` + KV cache) and does not fit in 16 GB system RAM / 4 GB VRAM on this laptop.
- `dictation.Session` hides the latency: background transcription at every 0.3 s pause (used if
  nothing was said after it), and at the release if speech ended 0.1 s before it (`stopping`),
  and pieces finished at pauses once 5 s is open (the pause needed shrinks from 0.35 s to 0.15 s
  as it grows; forced at 20 s), each transcribed with 2 s context before and 1.5 s after (no
  more: a cut waits while a background result covers everything said, and is made when speech
  comes again), keeping only whole words that *began* inside the piece (punctuation and word pieces go
  with their word: kept by token, a "?" timed into the pause went to the next piece, whose decode
  wrote "."). `join` keeps one mark at a cut (the later piece's, but "?"/"!" over ".") and makes
  the first word's capital agree with it (`_agree`, common words only). A pause is quiet below
  -45 dB *and* 10 dB above the room (the quietest frame of the last 3 s): with a fixed threshold,
  noise at -43 dB (a fan) hid every pause and 26 s of speech took 2.5 s after the stop. A
  noise-gated headset's digital silence leaves -45 in charge. Once speech is going it counts down
  to `HOLD_DB` (6) quieter, so a trailing-off last word isn't the pause after it. Audio before
  the next piece's context is dropped (`Session._forget`). Each dictation logs its pieces and room
  noise (numbers only).
- `Dictation`: only *recording* is one at a time (`recording`); the next dictation may record
  while the last is transcribed (`busy`). Each ends with one callback, delivered in start order;
  `on_done` carries the `tag` given to `listen()` (the target app). `App` holds back ones that
  finish while another records (`_backlog`) and pastes them when it stops. A stream sending no
  audio for `MIC_STALL_S` is reopened once, then reported; dictations stop at 30 min. The
  "ready in" time (log, About) counts from the release, tail included.
- Vocabulary (`vocabulary.py`): Settings > Vocabulary plus the dictionary's write sides become
  hotwords (score 1.5, per stream, so no reload; `bpe.vocab` is made from tokens.txt). Every
  decode then runs twice, plain and with hotwords, at the same time (RTF ~0.14 for both), and
  `merge` takes a hotword swap only where it sounds like what the plain decode heard: hotwords
  alone turned "colleague" into "Claude". Tested on SAPI-voice clips: jargon 32/50 -> 43/50,
  no plain sentence changed. Above 1.5, sound-alikes ("cloud" -> "Claude") got through.

## Layout (`murmur/`)
- `providers.py`: provider routing (`gemini`, `live`, `groq`, `auto`), segment merging and fallback.
- `gemini.py`: Google Gemini Transcribe 1 (`gemini-transcribe-1`) and Live (`gemini-transcribe-live-1`) streaming client.
- `groq_client.py`: Groq Cloud STT (`whisper-large-v3` ↔ `whisper-large-v3-turbo`), Smart AI
  cleanup (`qwen/qwen3.8-27b` ↔ `openai/gpt-oss-20b`), in-place Voice-Edit, 429 cooldowns, live
  quota tracking, TLS keep-alive pool, hallucination & assistant-reply guards.
- `recording.py`: shared microphone loop and per-press release/cancellation state.
- `indic.py`: Indian rupees/dates normalization and experimental local Hinglish romanization.
- `secrets.py`: Windows DPAPI (`CryptProtectData`) encrypted Groq and Gemini keys in `~/.murmur/secrets.json`.
- `audio_encode.py`: RMS silence trimming, quiet-voice normalization, WAV (<= 8 s) & in-memory MP3 (> 8 s).
- `retry_cache.py`: saves failed recording WAV + metadata (`~/.murmur/last_failed.*`) for 1-click retry.
- `model_download.py`: SHA-256 verified downloads for Parakeet v2 and Nemotron 3.5 ASR 0.6B.
- `engine.py`: loads one local model at a time — Parakeet TDT 0.6B v2 (`tokens()`) or Nemotron 3.5
  ASR Streaming 0.6B (`NemotronStream`, `transcribe_nemotron()`).
  `dictation.py`: session orchestration, `Session` (Parakeet), offline fallback and delivery.
- `cleanup.py`, `numbers.py`: line-for-line ports of `Cleanup.kt`, `Numbers.kt` (Android commit
  47e85ab), plus `numbers.tidy_digits` for numbers the model already writes as digits (3.30pm,
  500 rupees). `tests/test_android.py` is the Android app's own CleanupTest/NumbersTest: when the
  Kotlin changes, port it and regenerate those cases. `casing.capital_i` = `capitalizeI`, plus
  "for i" (code) and a list's "(i)". `audio.py`: SR, BLOCK, `db`, `level` (mics and dictation).
- `pipeline.process(text, settings)`: what `Dictation(tidy=...)` runs on a transcript: the
  cleanup steps the switches allow (`cleanup.tidy`'s, with `repeats.remove` (stutters: only
  small words never doubled on purpose; not "it"/"you"/"this", which end one clause and start the
  next without the comma) under `remove_fillers`), `casing.capital_i`, then `replace.dictionary`
  (vocabulary terms mapped to themselves first, for their exact spelling; not a plain
  capitalised word like "React", which would capitalise every "react"), `commands.apply` ("new
  line"/"new paragraph"; left alone as a noun: "an extra new line", "new line characters",
  "newline" mid-sentence), `replace.snippets` last (typed verbatim). Phrase keys turn hyphens to
  spaces *before* stripping ("pre-" once crashed every dictation).
  New text processing goes in its own module here, never in cleanup/numbers.
- `settings.py`: keys in DEFAULTS; ones the window may set are in OPTIONS with a validator
  (`Bridge.setOption` -> `App.set_option` (False if invalid; the page says so) ->
  `App.apply_settings`, which pushes them to history retention, sounds, the pill, the mic);
  the rest (hotkey, theme, learned) are checked on load by INTERNAL. Lists keep their valid
  items. Saved with fsync, the previous file kept as `settings.json.bak`; an unreadable file is
  set aside (`.broken`) and the backup used. `mics.py`: mics by name, MME's 31-char names
  expanded; "" is MME's Sound Mapper (follows Windows' current default); PortAudio is restarted
  (`refresh`) when Windows' device count changes, never under an open level `Monitor`.
  `sounds.py` (QSoundEffect, lazy), `startup.py` (Startup .lnk via the shell link COM object;
  a hidden PowerShell writing to Startup looked like malware to antivirus).
- `hotkey.py`: WH_KEYBOARD_LL hook; hold / double-tap hands-free / Esc cancel. Hotkeys are key
  names (`rctrl`, `ctrl`+`shift`+`vk_20`); combo trigger keys are swallowed, Win/Alt combos get
  a dummy key so Start/menus don't open. Also records a new hotkey for Settings (`problem`
  refuses typing keys and common shortcuts: Ctrl+letter, Win+letter, Alt+Tab). Injected keys
  and AltGr's fake Left Ctrl are ignored. Keys the hook thinks are down are checked with
  GetAsyncKeyState before a combo counts, and while held a WM_TIMER on the hook thread checks
  the hotkey still is (`_check_held`): the secure desktop eats key-ups. The hook body never lets
  an exception out (ctypes would return garbage = "swallow every key"). `rehook()` after the
  window's web view is made (see quirks).
- `inserter.py`: clipboard paste, then restores every clipboard format (images, files, rich
  text; GDI-handle formats skipped, EMF copied). One paste at a time; a paste within
  RESTORE_AFTER_S takes over the waiting restore (`_pending`), and the restore re-checks the
  sequence number once the clipboard is open. Ctrl+V has scan codes and waits for Shift/Alt/Win
  to be let go (a combo hotkey's other keys). Text left on the clipboard for the user (admin
  apps) is kept out of Win+V history. SendInput typing is a last resort only: Electron apps
  (Claude, VS Code) take typed keys slowly, in bursts, and can drop some.
- `pill.py`: Wispr-Flow-style bar (no live text by design). Spring-animated; masked so only the
  pill takes the mouse; WindowDoesNotAcceptFocus so clicks don't steal focus. A check mark after
  inserting; a clock in hands-free; dimmed while paused (a click resumes). Messages are elided
  to fit, and a click action is named (`show_message(action="Undo", on_click=...)`) and drawn
  in the accent (white on errors). Long details go in the log, not the bar. The resting bar
  hides while a fullscreen window fills its screen (`App._check_fullscreen` each second,
  `inserter.fullscreen_monitor`: no title bar and the whole screen, give or take 2 px; Chrome's
  fullscreen says it's maximised and stops 1 px short of an auto-hidden taskbar).
- `spacing.py`: space before a dictation when the char before the caret isn't whitespace/opener
  (pure `needs_space`). Read via UI Automation (comtypes, MTA thread, 150 ms limit) or
  EM_GETSEL/WM_GETTEXT for classic Edit; else same window + no typing within 2 min. The same
  read decides `casing.continue_sentence`: after a letter, digit, comma or dash the first word
  loses its capital, only if it's on `casing.COMMON` and not a user word or the start of a name
  in capitals. History keeps the text as typed. Windows-only so far (not in the Android app).
- Learning fixes (`learn_fixes`): `fixes.Watcher` snapshots the text around a paste (on the
  CaretReader thread, `CaretReader.run`), reads it again when the user typed in that window and
  paused 1 s, and a last time on leaving it / next dictation / 2 min. `learn.find_span` finds the
  pasted text in the read (anchors, no offsets), `learn.corrections` keeps misheard-word fixes
  (Windows' spell checker, `spell.py`, tells "Rohid" from real words); a fix counts when two
  reads agree. `learn.learning`: non-word fixes go in the dictionary at once, real-word ones in
  the vocabulary the second time; undo from the pill rejects for good. What was learned is kept
  in settings `learned_words` (not pruned, so undoing a removal keeps the mark; `learn.marked`
  shows only those still there) for the Dictionary page's Learned tag. Murmur's own window is
  never read (it answers on the UI thread). VS Code shows text only with screen reader support.
  In Claude (Electron) the pasted text wasn't found about half the time (Oct 2026); the log now
  says why (`_mismatch`, lengths only), and no-break/zero-width spaces are normalised (`_nl`).
- `logfile.py`: `~/.murmur/murmur.log` (rotating 1 MB x 2) plus sys/threading/unraisable hooks.
  Never log dictated text or keystrokes (`test_what_was_said_is_never_logged`).
- `ui/window.py`: QWebEngineView (off-the-record profile) showing `ui/web` (plain HTML/CSS/JS,
  no build step); `Bridge` is exposed over QWebChannel as `murmur`. `app.js` falls back to sample
  data outside Qt, so `ui/web` can be previewed with `python -m http.server` (`?setup` shows the
  first-run checklist with no history, `?paused` the paused state); extend `sampleBridge()` with
  every new slot. History entries from the try-it box (app "Murmur") aren't saved. The page
  (`_Page`) can't navigate anywhere but index.html. Murmur echoes every change the page makes, so
  lists redraw only when what they show changed (keys in `dataset.key`; history by entry times,
  only new rows animate, focus kept by `data-time`): a redraw drops focus and highlights. Rows can
  so be older than `state`: compare by value, not identity. History reloads wait
  `HISTORY_DELAY_MS` (after the bar's check mark) and only while the window shows;
  `history.load()` is cached by file stamp. Ctrl+wheel zoom is blocked (frame.py's hit test is
  in unzoomed px); recording a hotkey stops when the window loses focus.
- Home (Ctrl+1) includes a practice dialog, shortcut and statistics, plus searchable history
  grouped by date. Dictionary (Ctrl+2), Settings (Ctrl+3), About (Ctrl+4) and Snippets
  (Ctrl+5) are separate pages. Select text in a history row or right-click to fix a word.
  Dictionary merges vocabulary terms and the write side of correction pairs. See
  `putWord` in app.js. Removing words, snippets or history entries supports Ctrl+Z.
  External links are opened by name via `Bridge.openLink` and `window.LINKS`.
- The HTML sidebar and main pane share theme tokens in `ui/web/style.css`. Geist, Geist Mono,
  Phosphor icons and both landscape images ship locally. Regenerate the prints with
  `scripts/make_landscape.html`. The waveform logo is drawn by `style.logo_image` and
  `LOGO` in app.js. Run `scripts/make_icon.py` to refresh Windows icons.
- System follows Windows through Qt's `colorSchemeChanged`. The URL carries the resolved
  theme for first paint. Both theme selectors send `Bridge.setTheme`. After rendering a
  change, `applyTheme` calls `Bridge.themeShown` to match the native frame.
- `ui/frame.py`: no Windows title bar. WM_NCCALCSIZE keeps the frame (shadow, corners, resize,
  snap) but gives the caption to the page; WM_NCHITTEST makes the page's top strip
  (`TITLE_H` 36 px, minus `BUTTONS_W` for its min/max/close buttons, `.titlebar` in style.css)
  the caption. Maximised, the page stops
  2 px short of an auto-hidden taskbar's edge: a page covering the whole screen makes Qt treat
  the window as full screen and drop WS_CAPTION etc., which kills Windows' min/max/restore
  animations (and leaves it covering the taskbar on restore).
- `__main__.py`: `App(QObject)`; background threads only emit signals, UI work happens on the
  Qt thread. Single instance via QLocalServer: a second launch shows the window and exits.
  `--background` starts in the tray (used by the startup shortcut).
- Memory: private bytes ~1.05 GB once the model is loaded; onnxruntime's arena then grows with
  the longest piece decoded (~1.3 GB at 12-20 s, ~1.6 GB at 30 s) and keeps it until unload
  (hence `MAX_OPEN_S` 20). numpy's OpenBLAS would reserve ~350 MB and a thread per core:
  `OPENBLAS_NUM_THREADS=1` is set before numpy is imported. Chromium's in-process side ~160 MB,
  the page's renderer process ~130 MB. A closed window is released after `RELEASE_WINDOW_MIN` (`MainWindow.release`; Bridge
  keeps its app-signal connections in `_links` so `detach()` can undo them, or lambdas fire at
  the deleted window). With `save_memory`, `Dictation.unload()` drops the model after
  `IDLE_UNLOAD_MIN`; `listen()` preloads it, so it loads (~3.5 s) while you speak.

## Windows quirks
- Qt comes through qtpy: PySide6 (LGPL) on x64, PyQt6 on Windows on ARM, whose PySide6 wheels
  have no Qt WebEngine (up to 6.12; PySide6-WebEngine's win_arm64 wheel is empty). PyQt6 is GPL,
  so the x64 installer stays PySide6; the ARM64 one (built with ARM64 Python) is PyQt6 and so GPL.
  `murmur.spec` picks the binding by the build Python and pins `QT_API` to it, in the frozen app
  too (a runtime hook), see docs/INSTALLER.md. `requirements.txt` is
  x64 (PySide6), `requirements-arm64.txt` native ARM64 (PyQt6), both on `requirements-base.txt`;
  setup.bat picks by the venv's `sysconfig.get_platform()`. Not markers: `platform_machine` is the
  PC's, so x64 Python on ARM would get x64 PyQt6, which Smart App Control blocks (unsigned).
  Import from `qtpy.*`, never a binding, and stick to API
  both have: no `QPointF.toTuple()` (PySide-only); enums by qtpy's old short names work in
  QtCore/QtGui/QtWidgets only (elsewhere scope them: `QSoundEffect.Status.Ready`). Overriding
  `nativeEvent`, never return `super().nativeEvent(...)`: PyQt6's result is None, and handing that
  back crashes inside the window procedure (access violation in QtCore.pyd); return `False, 0`.
- Default hotkey is Right Ctrl because Wispr Flow owns Ctrl+Win.
- Windows silently drops a low-level keyboard hook that once takes longer than
  LowLevelHooksTimeout (at most 1 s) to answer; Python can't answer while another thread holds
  the GIL, and creating the QWebEngineView holds it ~1 s. Hence `HoldToTalk.rehook()`.
- The secure desktop (lock screen, Ctrl+Alt+Del, UAC) never shows a low-level hook its key-ups.
- PortAudio lists devices (and picks its default) once, when it starts; MME's "Microsoft Sound
  Mapper - Input" opens whatever Windows' default is at that moment.
- Clipboard watchers lock the clipboard for a moment after a write that carries the
  "exclude from history" formats; `inserter._wait_readable` waits before sending Ctrl+V.
- `setup.bat` puts its venv in `%USERPROFILE%\.murmur\venv` and history lives in `~/.murmur`:
  the Qt wheels nest files 176 chars deep (MAX_PATH), and Microsoft Store Python redirects
  AppData writes into its sandbox. The repo's own `.venv` is for development.
- Windows PowerShell 5.1 reads files as ANSI: don't round-trip source files through
  Get-Content/Set-Content (it garbles "…" and "₹").
- UIPI drops SendInput into apps of higher integrity (run as administrator): `inserter.paste`
  compares token integrity levels and copies instead. OpenProcessToken(TOKEN_QUERY) works on
  elevated processes from a normal one.
- The laptop mic (Realtek array, MME) opens in 40-75 ms, then fades in over ~300 ms; the stream
  is kept open 10 s after a dictation (`MIC_KEEP_OPEN_S`) so back-to-back ones aren't clipped.
- Classic Win32 Edit controls have no UIA TextPattern (only Value); RichEdit does.
