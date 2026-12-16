"""The thinking tick sounds when it should and, more importantly, when it should not.

It needs BUSY and SILENCE, both. Keyed off silence alone, it plays whenever a
run is open and nobody is talking; keyed off busy alone, it talks over the
announcements.
"""

import pytest

import sounds
from helpers import FakeNarrator, FakeRun
from selfdrive import driver as drivers


@pytest.fixture
def ticking(monkeypatch):
    ticks = []
    monkeypatch.setattr(sounds, "play_heartbeat_full",
                        lambda: ticks.append(1))
    driver = drivers.Driver()
    driver._narrator = FakeNarrator()
    driver._run = FakeRun()

    def count():
        before = len(ticks)
        driver._last_think_tick = 0.0
        for _ in range(6):
            driver._maybe_tick()
        return len(ticks) - before

    return driver, count


def test_idle_with_the_run_still_open_is_silent(ticking):
    _driver, count = ticking
    assert count() == 0


@pytest.mark.parametrize("quiet, expected", [(99.0, 1), (0.0, 0), (1.0, 0)],
                         ids=["quiet", "speaking", "only briefly quiet"])
def test_busy_ticks_only_when_quiet(ticking, quiet, expected):
    driver, count = ticking
    driver.set_busy(True)
    driver._narrator.quiet = quiet
    assert count() == expected


def test_silent_after_the_turn_ends(ticking):
    driver, count = ticking
    driver.set_busy(True)
    driver.set_busy(False)
    assert count() == 0


def test_a_silent_drive_never_ticks(ticking):
    driver, count = ticking
    driver.set_busy(True)
    driver._narrator.silent = True
    assert count() == 0


def test_busy_with_no_run_is_silent(ticking):
    driver, count = ticking
    driver._run = None
    driver.set_busy(True)
    assert count() == 0
