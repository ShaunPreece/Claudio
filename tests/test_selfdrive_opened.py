"""Straight after an app or a page opens (`Run.opened`), a silent drive's next
action does not wait for the screen reader: what it is saying then is its
reading of the whole new window or page, which a user would cut short by
acting."""

import pytest

from helpers import FakeGate, QuietChannel, bare_run
from selfdrive import system
from selfdrive.channel import MOVED, ActionResult


@pytest.fixture
def log(monkeypatch):
    log = []

    def wait(listener, since=None, check=None):
        log.append("waited")
        return 0.0

    monkeypatch.setattr(system, "wait_until_quiet", wait)
    return log


def _tab(run, log):
    def perform():
        log.append("acted")
        return ActionResult(True, MOVED, "done")

    run.do("press Tab", perform)


def test_the_first_action_after_an_open_does_not_wait_and_the_next_does(log):
    run = bare_run(QuietChannel(), gate=FakeGate(), reader=object())
    run.opened()
    _tab(run, log)
    _tab(run, log)
    assert log == ["acted", "waited", "acted"]
