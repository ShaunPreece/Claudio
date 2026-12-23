"""A step planned before something changed under it is refused until Claude
looks again.

Claude sends several steps at once. When one is refused, skipped or taken over,
or the user's own input goes into the target, the rest were planned on a window
that is not there any more and must not run.
"""

import pytest

from helpers import FakeGate, QuietChannel, bare_run
from selfdrive import choices
from selfdrive.channel import MOVED, ActionResult, ChannelError, Target
from selfdrive.run import DONE, REFUSED


class Channel(QuietChannel):
    def __init__(self):
        self.performed = []

    def numbered(self, _target, _index):
        return None

    def press(self, what):
        def perform():
            self.performed.append(what)
            return ActionResult(True, MOVED, f"pressed {what}")
        return perform

    def refuse(self):
        raise ChannelError("Number 1 is not in the window any more.")


class Window:
    """The run's dialog, opened by a pause and otherwise unused here."""

    def pause(self, _text, _choose):
        pass


def _run(answer=choices.CONTINUE):
    run = bare_run(Channel(), gate=FakeGate(answer))
    run._window = Window()
    return run


def test_a_step_sent_behind_a_refused_one_does_not_run():
    run = _run()
    assert run.act("press Delete", run._channel.refuse)["outcome"] == REFUSED
    out = run.act("press Control Z", run._channel.press("ctrl+z"))
    assert out["outcome"] == REFUSED
    assert "the step before this was refused" in out["detail"]
    assert run._channel.performed == []


def test_an_ungated_step_is_held_back_too():
    run = _run()
    run.act("press Delete", run._channel.refuse)
    assert run.do("press Tab", run._channel.press("tab"))["outcome"] == REFUSED
    assert run._channel.performed == []


def test_looking_again_lets_the_next_step_run():
    run = _run()
    run.act("press Delete", run._channel.refuse)
    run.looked()
    assert run.act("press Delete", run._channel.press("delete"))["outcome"] == DONE
    assert run._channel.performed == ["delete"]


def test_the_first_reason_is_kept():
    run = _run()
    run.act("press Delete", run._channel.refuse)
    run.act("press Control Z", run._channel.press("ctrl+z"))
    out = run.act("press Escape", run._channel.press("escape"))
    assert "the step before this was refused" in out["detail"]


def test_a_skipped_step_holds_back_the_rest():
    run = _run(choices.SKIP)
    run.act("press Delete", run._channel.press("delete"))
    run._gate.answer = choices.CONTINUE
    out = run.act("press Control Z", run._channel.press("ctrl+z"))
    assert "skipped" in out["detail"]
    assert run._channel.performed == []


def test_the_users_own_input_holds_back_the_next_step():
    run = _run()
    run._on_pause_change(True)
    out = run.do("press Down", run._channel.press("down"))
    assert "keyboard or mouse" in out["detail"]
    assert run._channel.performed == []


def test_the_users_input_is_not_reported_after_a_fresh_reading():
    run = _run()
    run._on_pause_change(True)
    run.looked()
    out = run.do("press Down", run._channel.press("down"))
    assert out["outcome"] == DONE
    assert "interfered" not in out


def test_a_launch_held_by_a_take_over_does_not_run():
    # guard=False skips only the target check: the user may have opened the
    # app themselves while they had the machine.
    run = _run()
    run._mark_stale("the user took over")
    out = run.do("open Notepad", run._channel.press("launch"), guard=False)
    assert out["outcome"] == REFUSED
    assert "List the windows again" in out["detail"]
    assert run._channel.performed == []


def test_listing_the_windows_clears_the_plan_when_there_is_no_target():
    run = _run()
    run._mark_stale("the user took over")
    run.windows_listed()
    out = run.do("open Notepad", run._channel.press("launch"), guard=False)
    assert out["outcome"] == DONE


def test_listing_the_windows_is_not_a_look_at_the_target():
    run = _run()
    run.target = object()
    run._mark_stale("the user used their own keyboard or mouse")
    run.windows_listed()
    assert run._stale is not None


def test_steps_that_work_carry_on():
    run = _run()
    run.act("press Delete", run._channel.press("delete"))
    run.do("press Tab", run._channel.press("tab"))
    assert run._channel.performed == ["delete", "tab"]


def pause(run):
    """The user's own input pausing the run, already let go again."""
    run._gate.pauses += 1
    run._mark_stale("the user used their own keyboard or mouse")
    return False


@pytest.mark.parametrize("already", [None, "the step before this was refused"])
def test_a_window_is_not_brought_forward_after_a_pause_in_its_announcement(
        already):
    """Even with a plan that was out of date before the pause, which bringing
    a window forward is allowed on."""
    run = bare_run(QuietChannel(), gate=FakeGate())
    run._stale = already
    run._channel.is_front = lambda _target: False
    focused = []
    run._channel.focus = focused.append
    run._narrator.announce = lambda *_a, **_kw: pause(run)
    out = run.open_target(Target(7, "Notepad"), "bring Notepad forward")
    assert out["outcome"] == "refused" and focused == []


def test_a_free_step_is_not_performed_after_a_pause_in_its_announcement():
    run = bare_run(QuietChannel(), gate=FakeGate())
    run.target = Target(7, "Notepad")
    run._channel.is_front = lambda _target: True
    run._gate.announce_step = lambda _d: pause(run)
    performed = []
    out = run.do("press Tab", lambda: performed.append(True), guard=False)
    assert out["outcome"] == "refused" and performed == []
