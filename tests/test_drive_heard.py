"""What a target announced is held for the next tool result
(`selfdrive.heard`), on every system."""

import threading
import time

from selfdrive import heard


def test_a_settled_take_waits_for_a_late_answer(monkeypatch):
    monkeypatch.setattr(heard, "_FIRST_WITHIN", 2.0)
    monkeypatch.setattr(heard, "_QUIET_AFTER", 0.05)
    held = heard.Heard()
    threading.Timer(0.1, held._keep, ("Inbox refreshed",)).start()
    began = time.monotonic()
    assert held.take_settled() == ["Inbox refreshed"]
    # Ended by the quiet after the answer, not by the time allowed for one.
    assert time.monotonic() - began < 1.0


def test_a_settled_take_gives_up_on_silence(monkeypatch):
    monkeypatch.setattr(heard, "_FIRST_WITHIN", 0.05)
    assert heard.Heard().take_settled() == []


def test_a_repeat_is_kept_once_and_whitespace_is_flattened():
    held = heard.Heard()
    held._keep("Saved")
    held._keep("Saved")
    held._keep("  two\r\nlines ")
    assert held.take() == ["Saved", "two lines"]
    assert held.take() == []
