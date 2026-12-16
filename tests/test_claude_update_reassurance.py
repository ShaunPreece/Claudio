"""A slow probe says it is still going, once per interval, in one chain.

A probe that ends and another that starts inside one interval must not leave
the first chain running beside the second, or the line is spoken twice.
"""

from types import SimpleNamespace

import pytest

from ui import claude_updates


class Timers:
    """Stands in for wx.CallLater: nothing fires until `fire`."""

    def __init__(self):
        self.pending = []

    def __call__(self, _ms, fn):
        timer = SimpleNamespace(fn=fn, stopped=False)
        timer.Stop = lambda: setattr(timer, "stopped", True)
        self.pending.append(timer)
        return timer

    def fire(self):
        due, self.pending = self.pending, []
        for timer in due:
            if not timer.stopped:
                timer.fn()


@pytest.fixture
def updates(monkeypatch):
    timers = Timers()
    monkeypatch.setattr(claude_updates.wx, "CallLater", timers)
    frame = SimpleNamespace(notify=lambda _text: None,
                            set_status=lambda _text: None,
                            show_state=lambda: None)
    made = claude_updates.ClaudeUpdates(frame)
    said = []
    made.dialog = SimpleNamespace()
    made._spoken = SimpleNamespace(say=said.append)
    return made, timers, said


def test_a_restarted_probe_has_one_chain(updates):
    made, timers, said = updates
    made._start_reassuring("checking")
    made._start_reassuring("updating")
    timers.fire()
    timers.fire()
    assert len(said) == 2
    assert all(line.startswith("Still updating.") for line in said)


def test_the_line_stops_with_the_probe(updates):
    made, timers, said = updates
    made._start_reassuring("checking")
    made._checking = False
    timers.fire()
    assert said == [] and not timers.pending


def test_the_line_stops_once_the_window_has_closed(updates):
    made, timers, said = updates
    made._start_reassuring("checking")
    made.dialog = None
    timers.fire()
    assert said == [] and not timers.pending
