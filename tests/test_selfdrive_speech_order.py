"""An action never happens until its announcement has been SPOKEN, in every
mode.

The announcement is the user's chance to stop something, so an action that
overtakes its own description is worse than one never announced. Listening
cannot check it, because the two only overlap sometimes, so a fake channel
records when each utterance really started and finished.
"""

import threading
import time

import pytest

from helpers import settle
from selfdrive import channel as channels
from selfdrive import choices as hk
from selfdrive import narrator as narration
from selfdrive import run as runs
from selfdrive import system
from selfdrive.gate import Gate


TASK = "open the Double Tap website"


class TimedChannel:
    name = "timed"
    blocks_until_spoken = True

    def __init__(self, delay=0.4):
        self.delay = delay
        self.log = []

    def speak(self, text, interrupt=False, poll=None):
        started = time.monotonic()
        deadline = started + self.delay
        while time.monotonic() < deadline:
            if poll is not None and poll():
                self.log.append(("cut", text, started, time.monotonic()))
                return False
            time.sleep(0.01)
        self.log.append(("spoke", text, started, time.monotonic()))
        return True

    def silence(self):
        pass

    def close(self):
        pass

    def finished_at(self, needle):
        for kind, text, _start, end in self.log:
            if kind == "spoke" and needle in text:
                return end
        return None

    def was_cut(self, needle):
        return any(kind == "cut" and needle in text
                   for kind, text, _s, _e in self.log)


@pytest.fixture
def channel():
    return TimedChannel()


@pytest.fixture
def speaker(channel):
    narrator = narration.Narrator(channel=channel)
    yield narrator
    narrator.shutdown()


@pytest.fixture
def run(speaker):
    made = runs.Run(speaker, system.RehearsalChannel(), "a timing check",
                    mode=hk.SUPERVISED)
    # A gate with no dialog behind it: `do` only needs hold(), which is pure
    # state.
    made._gate = Gate(speaker, mode=hk.SUPERVISED)
    return made


@pytest.fixture
def acted():
    return []


@pytest.fixture
def perform(acted):
    def action():
        acted.append(time.monotonic())
        return channels.ActionResult(True, "moved", "done")
    return action


def speak_opening(speaker):
    """The opening lines as `begin` speaks them: protected, so the first action
    announcement cannot drop them, and released only once all are out."""
    speaker.protect(True)
    try:
        speaker.say(f"The task is {TASK}")
        speaker.say("Pressing any key will pause the self drive")
    finally:
        speaker.protect(False)


def test_ungated_step_acts_after_its_announcement(channel, run, perform, acted):
    run.do(TASK, perform, guard=False)
    spoken_end = channel.finished_at(TASK)
    assert spoken_end is not None
    assert len(acted) == 1
    assert acted[0] >= spoken_end


def test_action_during_the_opening_is_still_announced_first(
        channel, speaker, run, perform, acted):
    # The model is set thinking while the opening lines play, so its first
    # action arrives mid-block.
    threading.Thread(target=speak_opening, args=(speaker,), daemon=True).start()
    time.sleep(0.05)
    run.do(TASK, perform, guard=False)
    spoken_end = channel.finished_at(f"I will {TASK}")
    assert spoken_end is not None, "the action ran with nothing said"
    assert len(acted) == 1
    assert acted[0] >= spoken_end
    # The opening lines. Losing one is silent and total.
    assert settle(lambda: channel.finished_at("Pressing any key") is not None)
    assert not channel.was_cut("The task is")


def test_nothing_acts_until_the_whole_opening_is_heard(
        channel, speaker, run, perform, acted):
    run._gate.start_opening()
    threading.Thread(target=lambda: run.do(TASK, perform, guard=False),
                     daemon=True).start()
    time.sleep(0.05)
    assert acted == []

    speak_opening(speaker)
    opening_done = time.monotonic()
    run._gate.finish_opening()

    assert settle(lambda: len(acted) == 1)
    assert acted[0] >= opening_done
    assert [k for k, _t, _s, _e in channel.log].count("spoke") >= 2



@pytest.fixture
def unattended(speaker):
    made = runs.Run(speaker, system.RehearsalChannel(), "a timing check",
                    mode=hk.UNATTENDED)
    made._gate = Gate(speaker, mode=hk.UNATTENDED)
    return made


def test_unattended_step_acts_after_its_announcement(
        channel, unattended, perform, acted):
    # Acting as the line starts lets the app's own speech talk over it.
    unattended.do(TASK, perform, guard=False)
    spoken_end = channel.finished_at(TASK)
    assert spoken_end is not None
    assert len(acted) == 1
    assert acted[0] >= spoken_end
