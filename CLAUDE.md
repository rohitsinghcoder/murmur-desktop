# Murmur Desktop

Private, on-device voice typing for Windows (Wispr Flow style). Windows companion to the Android
app at github.com/rohitsinghcoder/Murmur; keep behaviour in parity with its Kotlin sources.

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

## Speech model
- NVIDIA Parakeet TDT 0.6B v2 int8 (offline, not streaming) via sherpa-onnx 1.13.8 on CPU, 4
  threads, feat_dim 128, model_type nemo_transducer, modified_beam_search (hotwords need it; a
  greedy recognizer as well would load the model twice). RTF ~0.10 on a Ryzen 5 4600H. Chosen over the
  Android app's Nemotron streaming model: much better punctuation, and streaming split sentences
  at pauses ("like. Be something"). Live text isn't shown on Windows by design.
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
- `engine.py`: loads the model; `tokens()` returns (text piece, seconds) pairs.
  `dictation.py`: mic loop (after `DictationService.runSession`) and `Session`.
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
  shows only those still there) for the Words page's Learned tag. Murmur's own window is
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
- Pages: Home (checklist first, stats hidden until a dictation, history with an app filter and
  sticky day labels), Words, Settings, About (Ctrl+1..4). A click on a history row doesn't copy
  (so a word can be selected); right-click > "Fix …" adds it to Words. Words shows the
  vocabulary and dictionary as one list: a word is a dictionary write side, its "heard as" the
  pairs writing it; a word alone is a vocabulary term (`putWord` in app.js keeps both settings
  as they were). Removing words/snippets/history has Undo (toast, Ctrl+Z). Links open only by
  name (`Bridge.openLink`, `window.LINKS`); Murmur never checks for updates by itself.
- Design: dark zinc neutrals, one accent (#e07a50, burnt orange), Geist + Geist Mono (bundled),
  Phosphor icons (generated `icons.js`), no gradients/glows, no purple. Logo is an M made of five
  waveform bars, middle bar in the accent; drawn in both `style.logo_image` and `app.js` LOGO.
- Themes: settings `theme` is system/light/dark; System follows Windows via Qt's
  `colorSchemeChanged`. Colours are tokens in `style.css` per `[data-theme]`; never hardcode one
  in a rule. Dark shows depth by lightness, light by white surfaces with soft shadows, and uses
  deeper accent/green/red for text. The hands-free bar and logo tile stay dark in both. The
  theme is passed in the page URL so the first frame is right; title bar and tray menu follow.
  A switch crossfades the whole page as one view transition (`switchTheme` in app.js; per-element
  colour transitions went out of step and stuttered). The title bar is part of the page, so it
  fades with it; the frame's dark-mode flag (border) flips halfway (`Bridge.themeShown`).
- `ui/frame.py`: no Windows title bar. WM_NCCALCSIZE keeps the frame (shadow, corners, resize,
  snap) but gives the caption to the page; WM_NCHITTEST makes the page's top strip
  (`TITLE_H` 36 px, minus `BUTTONS_W` for its min/max/close buttons, `.titlebar` in style.css)
  the caption. A native caption can't be kept in step with the page's crossfade: its colour
  reached the screen 0-40 ms apart from the page's, varying with load. Maximised, the page stops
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
  PySide6 nests files 176 chars deep (MAX_PATH), and Microsoft Store Python redirects
  AppData writes into its sandbox. The repo's own `.venv` is for development.
- Windows PowerShell 5.1 reads files as ANSI: don't round-trip source files through
  Get-Content/Set-Content (it garbles "…" and "₹").
- UIPI drops SendInput into apps of higher integrity (run as administrator): `inserter.paste`
  compares token integrity levels and copies instead. OpenProcessToken(TOKEN_QUERY) works on
  elevated processes from a normal one.
- The laptop mic (Realtek array, MME) opens in 40-75 ms, then fades in over ~300 ms; the stream
  is kept open 10 s after a dictation (`MIC_KEEP_OPEN_S`) so back-to-back ones aren't clipped.
- Classic Win32 Edit controls have no UIA TextPattern (only Value); RichEdit does.
