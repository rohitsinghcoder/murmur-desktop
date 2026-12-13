# Contributing to Murmur Desktop

Start with a small, reproducible problem. You can help without an API key or microphone.
Search [existing issues](https://github.com/rohitsinghcoder/murmur-desktop/issues) before filing one.
For a new feature, describe the task you want to complete and which app you use.

## Reproduce a problem

Try **Home → Try dictation** with a made-up sentence. Compare it with the same sentence in
Notepad. Mention your Windows version, CPU architecture, Murmur version, engine and language.
For a formatting bug, give fictional input and the expected output. For example, **new line**
should insert one line break when commands are enabled.

Leave out recordings, API keys, clipboard contents, personal text, full logs and your data folder.
If a report could expose someone’s data, use a private reporting channel instead of a public issue.

## Make a change

Fork the repository and create a branch for one fix. In PowerShell with x64 Python 3.12, run

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements-dev.txt
.\.venv\Scripts\python -m ruff check .
.\.venv\Scripts\python -m pytest -q
```

The suite uses simulated audio and provider responses. To try real offline speech recognition,
follow the [source setup](README.md#running-from-source) and run `python -m murmur.selftest`
using the virtual environment. Check the [installer guide](docs/INSTALLER.md) for packaging changes.

For a text rule, start with a failing example in `tests/` and a nearby case that must stay unchanged.
For a UI fix, check keyboard navigation, both themes and Windows display scaling. Use synthetic
text in screenshots. In your pull request, explain what changed, include the test commands
and results, and list any platforms or devices you could not check.
