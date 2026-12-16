"""The Self Drive driver, with no window, no real engine and no voice.

The rules easiest to break by accident:

  - BEING LENT AN ENGINE IS NOT A DRIVE. Read the other way, a conversation
    that has never driven hands every reply to the driver and goes mute.
  - ONLY THE LAST THING CLAUDE WRITES IS SPOKEN, at the end of the turn.
    Everything before it is working-out, arriving while the user is listening to
    the app being driven.
  - NOTHING WRITTEN BEFORE A STOP IS SPOKEN AFTER IT. It answers a question the
    user has just withdrawn and delays "Stopped".
  - STOPPING IS TWO HALVES: cancelling the turn stops Claude asking for more
    steps, aborting the run makes the stop audible.
  - THE BORROWED ENGINE IS NEVER SHUT DOWN. It belongs to the conversation the
    user is talking to.
"""

from types import SimpleNamespace

import pytest

from helpers import FakeEngine, FakeNarrator, patch_driver, settle
from selfdrive import driver as drivers


@pytest.fixture
def lent(monkeypatch):
    """A driver lent a conversation's engine, with no drive started."""
    narrator = FakeNarrator()
    made = patch_driver(monkeypatch, narrator)
    engine = FakeEngine()
    driver = drivers.Driver(options=drivers.Options(rehearse=True),
                            on_line=lambda _line: None)
    driver.borrow_engine(engine)
    yield SimpleNamespace(driver=driver, narrator=narrator, made=made,
                          engine=engine)
    driver.finish()


def test_an_attached_drive_ends_with_its_turn(lent):
    driver, narrator, made = lent.driver, lent.narrator, lent.made
    assert not driver.active

    briefing = driver.attach("check the settings page")
    assert driver.active
    assert ("begin", None) in made[-1].calls
    assert "SELF DRIVE" in briefing
    assert "check the settings page" in briefing
    assert lent.engine.calls == []

    driver.set_busy(True)
    driver.note_text("Looking at the page.")
    driver.note_text("The settings page is open.")
    driver.notify_turn_ended()
    assert settle(lambda: ("end", None) in made[-1].calls)
    assert narrator.said == ["The settings page is open."]
    # The voice goes after the closing remark, not before.
    assert not driver.active
    assert settle(lambda: narrator.shut_down)

    driver.finish()
    assert ("shutdown", None) not in lent.engine.calls


def test_stop_is_both_halves_and_drops_held_text(lent):
    driver, narrator, made = lent.driver, lent.narrator, lent.made
    driver.attach("find the video")
    driver.set_busy(True)
    driver.note_text("Working on it.")
    driver.abort()
    assert ("abort", None) in made[-1].calls
    assert ("interrupt", None) in lent.engine.calls
    driver.notify_turn_ended()
    assert settle(lambda: ("end", None) in made[-1].calls)
    assert narrator.said == []


def test_a_second_drive_waits_for_the_first_to_end(lent):
    driver = lent.driver
    driver.attach("open the site")
    with pytest.raises(drivers.DriverError):
        driver.attach("open another site")
    driver.end_drive("Opened.")
    driver.attach("open another site")
    assert lent.made[-1].task == "open another site"


def test_finish_keeps_the_borrowed_engine(lent):
    driver = lent.driver
    driver.attach("check the settings page")
    driver.finish()
    assert not driver.active
    assert settle(lambda: lent.narrator.shut_down)
    assert ("shutdown", None) not in lent.engine.calls
    assert driver.finish() is None
    # The next drive still has the conversation to ride on.
    driver.attach("check it again")
    assert driver.active
