"""Command and the key left of Z moves between Claudio's windows on a Mac,
each a process of its own (`ui.window_cycle`)."""

import pytest


pytest.importorskip("wx")

from ui import window_cycle  # noqa: E402


WINDOWS = [(100, 100), (200, 200), (300, 300)]


@pytest.mark.parametrize("own, backwards, chosen", [
    ((100, 100), False, (200, 200)),
    ((300, 300), False, (100, 100)),
    ((100, 100), True, (300, 300)),
])
def test_it_goes_round_the_windows(own, backwards, chosen):
    assert window_cycle.next_window(WINDOWS, own, backwards) == chosen


def test_with_one_window_there_is_nowhere_to_go():
    assert window_cycle.next_window([(100, 100)], (100, 100)) is None


def test_the_windows_are_in_the_order_their_processes_started(monkeypatch):
    monkeypatch.setattr(window_cycle.peers, "find", lambda: [300, 200])
    monkeypatch.setattr(window_cycle.peers, "windows",
                        lambda pid: [{"hwnd": pid, "name": "x"}])
    assert window_cycle._windows((250, 250)) == [
        (200, 200), (250, 250), (300, 300)]


def test_a_window_that_does_not_answer_is_left_out(monkeypatch):
    monkeypatch.setattr(window_cycle.peers, "find", lambda: [300])
    monkeypatch.setattr(window_cycle.peers, "windows", lambda pid: None)
    assert window_cycle._windows((250, 250)) == [(250, 250)]
