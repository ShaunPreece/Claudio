"""A silent drive holds each action until the screen reader has finished.

The reader's speech is the whole of a silent drive's narration, so an action
fired while it is still talking cuts the description of the last one short.
The wait is checked here against scripted sound and a clock that only moves
when the wait sleeps.
"""

import time

import pytest

from helpers import Clock, QuietChannel, bare_run, settle
from selfdrive import choices as hk
from selfdrive import system
from selfdrive.channel import MOVED, ActionResult
from selfdrive.narrator import Aborted
from selfdrive.run import DONE
from win.selfdrive import reader_audio


class Heard:
    """A listener that heard sound over the given (start, end) spans."""

    def __init__(self, clock, spans):
        self.clock = clock
        self.spans = spans

    @property
    def last_sound(self):
        now = self.clock()
        return max([min(now, b) for a, b in self.spans if a <= now], default=0.0)


def wait(spans, at=0.0, since=None, check=None):
    clock = Clock(at)
    return reader_audio.wait_until_quiet(
        Heard(clock, spans), since=since, check=check, clock=clock,
        sleep=clock.sleep)


def test_silence_while_the_model_thought_lets_the_step_straight_through():
    assert wait([(0, 2.0)], at=5.0, since=0.0) == 0


def test_a_step_sent_straight_behind_an_action_waits_for_the_reader():
    # The reader starts a moment after the action, and is waited out.
    assert wait([(5.3, 7.0)], at=5.0, since=5.0) == pytest.approx(
        2.0 + reader_audio.QUIET_FOR, abs=0.06)


def test_a_silent_reader_holds_a_step_behind_an_action_for_the_gap_only():
    assert wait([], at=5.0, since=5.0) == pytest.approx(
        reader_audio.QUIET_FOR, abs=0.06)


def test_the_wait_ends_a_gap_after_the_speech():
    assert wait([(0, 3.0)], at=1.0) == pytest.approx(
        2.0 + reader_audio.QUIET_FOR, abs=0.06)


def test_a_pause_inside_the_speech_does_not_end_the_wait():
    # Half a second between utterances, as measured from NVDA.
    assert wait([(0, 1.0), (1.5, 2.5)], at=0.5) == pytest.approx(
        2.0 + reader_audio.QUIET_FOR, abs=0.06)


def test_a_reader_that_never_stops_is_given_up_on():
    assert wait([(0, 100)]) == pytest.approx(reader_audio.LONGEST, abs=0.06)


def test_the_stop_key_ends_the_wait():
    def stopped():
        raise Aborted("stopped")

    with pytest.raises(Aborted):
        wait([(0, 100)], check=stopped)


# ---- a line put in front of the reader, for a caller that cannot block -----
#
# A dialog speaking through `ui.spoken_steps` has to know when a line has been
# read before it says the next one, or launches an installer over the top of
# it.

class Sounded:
    """A listener whose last sound is set by hand."""

    def __init__(self, last_sound=0.0):
        self.last_sound = last_sound


def test_a_line_is_not_finished_merely_because_the_reader_is_quiet():
    # A reader takes a moment to start, so silence on its own is the answer
    # that leaves a sentence half said.
    assert not reader_audio.has_been_spoken(Sounded(0.0), said_at=10.0,
                                            now=10.2)


def test_a_line_is_finished_once_the_reader_has_stopped_again():
    reader = Sounded(last_sound=12.0)
    assert not reader_audio.has_been_spoken(reader, said_at=10.0, now=12.5)
    assert reader_audio.has_been_spoken(
        reader, said_at=10.0, now=12.0 + reader_audio.QUIET_FOR)


def test_a_line_nothing_ever_reads_does_not_hold_the_caller_for_ever():
    # No reader running, or one with speech off. Every poll would otherwise
    # answer no until the caller's own cap.
    assert reader_audio.has_been_spoken(
        Sounded(0.0), said_at=10.0, now=10.0 + reader_audio.STARTS_WITHIN)


class Meter:
    def __init__(self, levels):
        self.levels = levels
        self.closed = False

    def peak(self):
        return self.levels.pop(0) if self.levels else 0.0

    def close(self):
        self.closed = True


def test_the_listener_notes_sound_and_closes_its_meter():
    meter = Meter([0.0, 0.0, 0.4])
    listener = reader_audio.Listener(opener=lambda: meter)
    listener.start()
    began = listener.last_sound
    assert settle(lambda: listener.last_sound > began)
    listener.stop()
    assert meter.closed


def test_a_listener_with_no_audio_never_hears_anything():
    listener = reader_audio.Listener(opener=lambda: None)
    listener.start()
    began = listener.last_sound
    time.sleep(0.2)
    listener.stop()
    assert listener.last_sound == began


class Gate:
    def __init__(self, log):
        self.log = log

    def ask(self, description, always=False):
        self.log.append("ask")
        return hk.CONTINUE

    def hold(self, description=None):
        self.log.append("hold")

    def announce_step(self, description):
        self.log.append("announced")

    def aborted(self):
        return False


def _run(log, waiting):
    return bare_run(QuietChannel(), gate=Gate(log),
                    reader=object() if waiting else None)


def _perform(log):
    def perform():
        log.append("acted")
        return ActionResult(True, MOVED, "done")
    return perform


@pytest.fixture
def log(monkeypatch):
    log = []
    def wait(listener, since=None, check=None):
        log.append("waited")
        return 0.0

    monkeypatch.setattr(system, "wait_until_quiet", wait)
    return log


def test_a_silent_drive_waits_before_the_gate(log):
    run = _run(log, waiting=True)
    assert run.do("press Tab", _perform(log))["outcome"] == DONE
    assert run.act("press Send", _perform(log))["outcome"] == DONE
    # Before the gate, so a key pressed during the wait pauses THIS step. A
    # free step holds again after its announcement, for a pause during it.
    assert log == ["waited", "hold", "announced", "hold", "acted",
                   "waited", "hold", "ask", "acted"]


def test_any_other_drive_does_not_wait(log):
    run = _run(log, waiting=False)
    run.do("press Tab", _perform(log))
    run.act("press Send", _perform(log))
    assert "waited" not in log

