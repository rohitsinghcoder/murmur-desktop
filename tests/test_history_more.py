"""History: streaks, retention edges, the old AppData file, damaged lines, export by day."""
import json
import time

import pytest

from murmur import history

DAY = 86400


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(history, "DIR", tmp_path)
    monkeypatch.setattr(history, "FILE", tmp_path / "history.jsonl")
    monkeypatch.setattr(history, "_OLD_FILE", tmp_path / "old" / "history.jsonl")
    monkeypatch.setattr(history, "keep", "forever")
    return tmp_path


def at(days_ago, text="Hello.", audio_ms=3000, app="notepad.exe"):
    return {"time": int((time.time() - days_ago * DAY) * 1000), "text": text, "audioMs": audio_ms, "app": app}


@pytest.mark.parametrize("days, streak", [
    ([0], 1),
    ([0, 1, 2], 3),
    ([1, 2], 2),  # today's first dictation hasn't happened yet: the streak still counts
    ([0, 2], 1),  # a day missed
    ([2, 3], 0),
    ([0, 0, 0], 1),  # several in a day count once
])
def test_streak(days, streak):
    assert history.stats([at(d) for d in days])["streak"] == streak


def test_stats_ignore_entries_missing_fields():
    s = history.stats([{"text": "one two"}, {"time": int(time.time() * 1000)}])
    assert s["words"] == 2 and s["dictations"] == 2 and s["wpm"] == 0


def test_damaged_lines_are_skipped(store):
    good = json.dumps(at(0))
    history.FILE.write_text(f"{good}\n{{\"time\": 1, \"te\n\n{good}\n", encoding="utf-8")
    assert len(history.load()) == 2


def test_history_from_the_old_appdata_place_is_moved(store):
    old = history._OLD_FILE
    old.parent.mkdir()
    old.write_text(json.dumps(at(0, "From before.")) + "\n", encoding="utf-8")
    assert [e["text"] for e in history.load()] == ["From before."]
    assert history.FILE.exists() and not old.exists() and not old.parent.exists()


def test_the_old_file_never_overwrites_the_new_one(store):
    history.FILE.write_text(json.dumps(at(0, "New.")) + "\n", encoding="utf-8")
    history._OLD_FILE.parent.mkdir()
    history._OLD_FILE.write_text(json.dumps(at(0, "Old.")) + "\n", encoding="utf-8")
    assert [e["text"] for e in history.load()] == ["New."]


def test_retention_keeps_the_boundary_day(store):
    history.FILE.write_text("".join(json.dumps(at(d, f"{d}")) + "\n" for d in (31, 29.9, 0)), encoding="utf-8")
    history.keep = "month"
    history.prune()
    assert [e["text"] for e in history.load()] == ["0", "29.9"]


def test_an_unknown_retention_keeps_everything(store):
    history.FILE.write_text(json.dumps(at(4000)) + "\n", encoding="utf-8")
    history.keep = "decade"
    history.prune()
    assert len(history.load()) == 1


def test_blank_dictations_are_not_saved(store):
    history.add("   ", 1000, "notepad.exe")
    assert not history.FILE.exists()


def test_export_groups_by_day_oldest_first(store):
    # The file is in the order dictations were added, which export keeps. Around noon, so the
    # test gives the same days whenever it runs.
    noon = time.mktime(time.localtime()[:3] + (12, 0, 0, 0, 0, -1))

    def entry(days_ago, minutes, text):
        return {"time": int((noon - days_ago * DAY + minutes * 60) * 1000), "text": text, "audioMs": 1000}
    entries = (entry(2, 0, "Earlier"), entry(2, 5, "Later"), entry(0, 0, "Now"))
    history.FILE.write_text("".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8")
    out = store / "h.txt"
    assert history.export(out) == 3
    text = out.read_text(encoding="utf-8")
    headings = [line for line in text.splitlines() if line and set(line) == {"="}]
    assert len(headings) == 2  # two days
    assert text.index("Earlier") < text.index("Later") < text.index("Now")
