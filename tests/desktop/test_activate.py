"""`activate` tells a dropped command from a slow one.

The instant after a command goes out, a control that has not changed YET and one
that never will look identical. Called "did not land", a toggle that did land
invites a retry that silently puts it back; called landed, a dropped command
leaves the run believing something false. The Slow checkbox is the positive
control for the wait, Dropped the negative.
"""

import time

import pytest
from target_windows import SLOW_BY

from win.selfdrive import uia


pytestmark = pytest.mark.desktop


@pytest.fixture(scope="module")
def window(open_window):
    opened = open_window("activate")
    # Through the channel, as a run does: activate refuses a number no look
    # gave out.
    opened.channel.describe(opened.target)
    opened.numbers = {found.name: found.index
                      for found in uia.read_window(opened.hwnd)}
    return opened


def act(window, name):
    window.focus()
    started = time.monotonic()
    result = window.channel.activate(window.target, window.numbers[name])
    return result, time.monotonic() - started


def test_ordinary_checkbox_confirms_without_waiting(window):
    result, took = act(window, "Instant")
    assert result.landed is True
    assert result.detail.endswith("reads as on")
    assert took < 1.0


def test_late_answer_is_caught_by_the_wait(window):
    result, took = act(window, "Slow")
    assert result.landed is True
    assert result.detail.endswith("reads as on")
    # Passing without having waited would mean the checkbox is not actually
    # slow, and the test proves nothing.
    assert took >= SLOW_BY


def test_dropped_command_is_reported_as_not_landed(window):
    result, took = act(window, "Dropped")
    assert result.landed is False
    assert "still reads as off" in result.detail
    assert took >= 2.5


def test_a_slider_set_to_a_level_tells_its_app(window):
    # The trackbar reads as the new level whether or not the app was told.
    window.focus()
    number = next(found.index for found in uia.read_window(window.hwnd)
                  if uia.CONTROL_TYPES.get(found.control) == "slider")
    result = window.channel.set_field(window.target, number, "70")
    assert result.landed is True
    assert window.title().endswith("level 70")


def test_choosing_what_is_already_chosen_is_a_success(window):
    # Nothing can change, so waiting for a change would spend the whole budget.
    result, took = act(window, "First choice")
    assert result.landed is True
    assert "already selected" in result.detail
    assert took < 1.0
