import ctypes
import json
import sys

from focus_log import FocusLog


# A real top-level window for the hooks to watch: the Windows desktop. Any
# handle does elsewhere, where the watch is a stand-in.
_SOME_WINDOW = (ctypes.windll.user32.GetDesktopWindow()
                if sys.platform == "win32" else 1)


def _records(path):
    with open(path, encoding="utf-8") as handle:
        return [json.loads(line) for line in handle]


def test_records_carry_their_source_and_fields(tmp_path):
    path = tmp_path / "focus.jsonl"
    log = FocusLog(enabled=True, path=str(path))
    log.event("chat", {"what": "focusin", "to": "button#send 'Send'"})
    log.event("app", {"what": "focus_input"})
    log.close()
    first, second = _records(path)
    assert first["ev"] == "chat" and first["to"] == "button#send 'Send'"
    assert second["ev"] == "app" and second["what"] == "focus_input"


def test_off_writes_nothing_and_starts_no_hooks(tmp_path):
    path = tmp_path / "focus.jsonl"
    log = FocusLog(enabled=False, path=str(path))
    log.attach(_SOME_WINDOW)
    log.event("chat", {"what": "focusin"})
    assert log._watch is None
    assert not path.exists()


def test_hooks_follow_the_switch(tmp_path):
    log = FocusLog(enabled=False, path=str(tmp_path / "focus.jsonl"))
    log.attach(_SOME_WINDOW)
    log.set_enabled(True)
    assert log._watch is not None
    log.set_enabled(False)
    assert log._watch is None
    log.close()


def test_stream_log_keeps_its_own_name(tmp_path, monkeypatch):
    import stream_log

    monkeypatch.setattr("paths.logs_dir", lambda: str(tmp_path))
    log = stream_log.StreamLog(enabled=True)
    assert "stream-" in log.path
    log.close()


def test_writers_opened_in_the_same_second_get_their_own_files(
        tmp_path, monkeypatch):
    import stream_log

    monkeypatch.setattr("paths.logs_dir", lambda: str(tmp_path))
    monkeypatch.setattr(stream_log.time, "localtime",
                        lambda: (2026, 1, 1, 12, 0, 0, 3, 1, 0))
    first = stream_log.StreamLog(enabled=True)
    second = stream_log.StreamLog(enabled=True)
    first.event("one")
    second.event("two")
    first.close()
    second.close()
    assert first.path != second.path
    assert [r["ev"] for r in _records(first.path)] == ["one"]
    assert [r["ev"] for r in _records(second.path)] == ["two"]


def test_only_the_newest_files_of_a_log_are_kept(tmp_path, monkeypatch):
    import stream_log

    monkeypatch.setattr("paths.logs_dir", lambda: str(tmp_path))
    for day in range(1, 26):
        (tmp_path / f"stream-202601{day:02d}-120000-1.jsonl").write_text("")
    (tmp_path / "focus-20260101-120000-1.jsonl").write_text("")
    log = stream_log.StreamLog(enabled=True)
    log.close()
    kept = sorted(path.name for path in tmp_path.glob("stream-*.jsonl"))
    assert len(kept) == stream_log.KEEP_FILES
    assert kept[0] == "stream-20260107-120000-1.jsonl"
    assert (tmp_path / "focus-20260101-120000-1.jsonl").exists()
