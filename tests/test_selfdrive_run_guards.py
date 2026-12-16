"""A drive's run and driver at the edges.

  - ONE DRIVE AT A TIME. A second bracket would leave the first run's
    watcher and dialog with nothing to end them, so a second start_drive must
    be refused before it tries.
  - A STEP THAT GOES WRONG PART WAY IS NOT "REFUSED": it may have happened.
  - A STOP CANNOT BE LOST in the gap before a question is asked.
  - A TAKE-OVER OR A TURN ENDING mid-step resumes nothing and performs nothing.
"""

import threading
import types

import pytest

from helpers import (
    FakeEngine,
    FakeGate,
    FakeNarrator,
    FakeRun,
    QuietChannel,
    bare_run,
    call_tool,
    patch_driver,
)
from selfdrive import choices
from selfdrive import driver as drivers
from selfdrive.channel import Reading, Target
from selfdrive.gate import Gate
from selfdrive.narrator import Aborted
from selfdrive.tools import Pending


pytestmark = pytest.mark.usefixtures("live_windows")


def _run():
    return bare_run(QuietChannel(), gate=FakeGate())


def test_a_second_drive_is_refused_while_one_is_live(monkeypatch):
    made = patch_driver(monkeypatch, FakeNarrator())
    driver = drivers.Driver(options=drivers.Options(rehearse=True))
    driver.borrow_engine(FakeEngine())
    driver.attach("check the settings page")
    with pytest.raises(drivers.DriverError, match="already under way"):
        driver.attach("do something else")
    # Nothing new was built, so nothing tried to start watching again.
    assert len(made) == 1
    driver.finish()


class _WedgedRun(FakeRun):
    """A run whose watcher never starts until `released` is set."""

    released = threading.Event()

    def begin(self, on_claimed=None, user_window=None):
        self.released.wait(5)


def test_a_watcher_that_never_starts_fails_the_start(monkeypatch):
    patch_driver(monkeypatch, FakeNarrator())
    monkeypatch.setattr(drivers.runs, "Run",
                        lambda _narrator, _channel, task, **kwargs:
                        _WedgedRun(task, kwargs.get("mode")))
    driver = drivers.Driver(options=drivers.Options(rehearse=True))
    driver.borrow_engine(FakeEngine())
    monkeypatch.setattr(driver, "CLAIM_WITHIN", 0.01)
    try:
        with pytest.raises(drivers.DriverError, match="in time"):
            driver.attach("check the settings page")
        # Ended, so the next drive is not refused as already under way.
        assert driver._run is None
    finally:
        _WedgedRun.released.set()


def test_a_bracket_cannot_be_opened_twice():
    run = _run()
    with pytest.raises(RuntimeError, match="already open"):
        run.begin()


def test_a_step_that_breaks_part_way_is_failed_not_refused():
    run = _run()

    def perform():
        raise OSError("the window closed")

    out = run.act("press OK", perform)
    assert out["outcome"] == "failed"
    assert "not known whether it happened" in out["detail"]
    # And the steps planned behind it are held until Claude looks again.
    assert run.act("press Next", perform)["outcome"] == "refused"


def test_a_stop_just_before_the_question_is_not_lost():
    gate = Gate(FakeNarrator(), mode=choices.STEP_BY_STEP)
    gate.on_ask = lambda _text: None
    held = gate.hold

    def hold_then_stopped(description=None):
        held(description)
        gate.release()

    gate.hold = hold_then_stopped
    with pytest.raises(Aborted):
        gate.ask("press Delete")


@pytest.mark.parametrize("step", [
    lambda run: run.act("press Delete", lambda: None),
    lambda run: run.do("press Tab", lambda: None),
    lambda run: run.wait("wait for the page", lambda _stop: None),
    lambda run: run.open_target(Target(7, "Notepad"), "bring Notepad forward"),
])
def test_a_step_after_stop_ended_the_run_is_stopped_not_a_crash(step):
    # `end()` clears the gate on the turn-end thread, which a step waiting for
    # the screen reader to finish can find once it carries on.
    run = bare_run(QuietChannel())
    with pytest.raises(Aborted):
        step(run)


def test_a_take_over_that_outlives_its_turn_resumes_nothing():
    run = _run()
    run._watcher = None
    run.target = Target(7, "Hydra")
    focused = []
    run._channel.focus = focused.append
    run._safe_say = lambda *_a, **_kw: None
    ended = threading.Event()

    def take_over(_prompt):
        run._gate = None      # the turn ends while the user types
        ended.set()
        return "submit it"

    run._on_take_over = take_over
    run._pending_message = None
    run._collect_paused_instruction()
    assert ended.is_set()
    assert focused == []
    assert run._pending_message is None


def test_a_take_over_during_an_approval_refuses_the_step():
    # Paused while the step was being asked about, then taken over with an
    # instruction: the ask resumes, and the step must not be performed.
    run = _run()
    performed = []

    def ask(_description, always=False):
        run._pending_message = "nothing was in the message box"
        run._mark_stale("the user took over")
        return choices.CONTINUE

    run._gate.ask = ask
    step = run.act("send it", lambda: performed.append(True))
    assert performed == []
    assert step["outcome"] == "refused"
    assert run.take_pending_message() == "nothing was in the message box"


def test_a_closed_target_is_said_and_dropped():
    narrator = FakeNarrator()
    channel = QuietChannel()
    channel.closed = lambda _target: True
    run = bare_run(channel, gate=FakeGate(), narrator=narrator,
                   target=Target(7, "Claudio (DEV) ClaudeSandbox"))
    out = call_tool(run, "look", {})
    assert "has closed" in out["content"][0]["text"]
    assert out.get("is_error") is True
    assert run.target is None
    assert narrator.said == ["Claudio (DEV) ClaudeSandbox has closed."]


class _NothingReadable(QuietChannel):
    """A target with no accessibility information, photographed as a stub."""

    def describe(self, _target, _containing=None, _within=None):
        return Reading("", empty=True)

    def see(self, _target, _grid=True):
        return types.SimpleNamespace(png=b"png", legend=lambda name: name)


def test_an_empty_look_through_pending_is_said_before_the_picture():
    # The app builds the tools over `Pending`, which forwards reads to the
    # run but not assignments: what `look` learns has to reach the run itself.
    narrator = FakeNarrator()
    run = bare_run(_NothingReadable(), gate=FakeGate(), narrator=narrator,
                   target=Target(7, "Paint"))
    pending = Pending(types.SimpleNamespace(run=run))
    call_tool(pending, "look", {})
    call_tool(pending, "see", {})
    assert narrator.said == [
        "No accessibility info found. Using screenshots and mouse to drive "
        "Paint."]


def test_a_reading_waits_out_a_pause():
    run = _run()
    order = []
    run._gate.hold = lambda *_a: order.append("held")
    run.look(lambda: order.append("read"))
    # Not held when nothing is paused, so the opening block does not hold it.
    assert order == ["read"]
    run._gate.paused = lambda: True
    run.look(lambda: order.append("read"))
    assert order == ["read", "held", "read"]


def test_a_watch_outliving_its_turn_reads_the_gate_safely():
    # A `wait_for` watch runs on a thread `asyncio.to_thread` cannot cancel,
    # and keeps polling while `end()` clears the gate.
    run = _run()
    gate = run._gate
    gate.paused = lambda: False
    gate.aborted = lambda: False
    gate.hold = lambda *_a: None
    done = threading.Event()
    errors = []

    def poll():
        try:
            while not done.is_set():
                run.paused()
                run.aborted()
                run.wait_out_pause()
        except Exception as exc:  # noqa: BLE001 - the thread's entry point
            errors.append(exc)

    poller = threading.Thread(target=poll)
    poller.start()
    for _ in range(20000):
        run._gate = None
        run._gate = gate
    done.set()
    poller.join()
    assert errors == []
