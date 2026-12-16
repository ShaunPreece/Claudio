"""Every Self Drive decision is made in one dialog (`ui/drive_dialog.py`).

  - A PAUSE SAYS NOTHING. Our voice is cut, and the dialog the run opens is
    read by the screen reader.
  - THE PAUSE DIALOG SAYS WHAT WAS DONE, never what was about to be: that step
    is refused on Continue.
  - A STEP'S QUESTION GOES TO THE DIALOG, with the watcher disarmed while it
    is up and the target back in front before the answer lets the step go.
  - A DRIVE WITH NO DIALOG, OR NO WATCHER, DOES NOT START.
  - ESCAPE CONTINUES A PAUSE AND SKIPS A STEP, which may be one that cannot
    be undone.
  - RETURN PRESSES THE FOCUSED BUTTON, not the default, which macOS would
    otherwise give it wherever focus is.
"""

import threading
import time

import pytest
import wx

from helpers import FakeDriveWindow, FakeNarrator, FakeRun, bare_run, settle, wired_run
from selfdrive import choices
from selfdrive import driver as drivers
from selfdrive import run as runs
from selfdrive.channel import MOVED, ActionResult
from ui import drive_dialog


class Channel:
    acts = True

    def __init__(self, order=None):
        self.order = order if order is not None else []

    def focus(self, target):
        self.order.append("focus")

    def is_front(self, _target):
        return True

    def heard(self):
        return []

    def heard_settled(self):
        return []


def drive(mode=choices.UNATTENDED, channel=None):
    """A wired run whose last step pressed Send message."""
    run, gate, narrator, window = wired_run(
        channel, mode, "check the attachments in Hydra")
    run.steps.append(runs.Step("press Send message", runs.DONE))
    return run, gate, narrator, window


def test_a_pause_says_nothing_and_opens_the_dialog():
    _run, gate, narrator, window = drive()
    gate.pause("keyboard")
    assert narrator.said == []
    assert narrator.silenced == 1
    assert window.calls[0][0] == "pause"


def test_the_pause_names_the_last_step_and_not_the_next():
    _run, gate, _narrator, window = drive()
    gate.pause("keyboard")
    opened = window.calls[0][1]
    assert opened.startswith("You pressed a key, so Self Drive has paused.")
    assert "The last thing done: press Send message." in opened
    assert "about to" not in opened
    assert opened.endswith("Claude looks at the window again before doing "
                           "anything.")


def test_the_interrupted_step_is_refused_on_continue():
    run, gate, _narrator, _window = drive()
    gate.pause("keyboard")
    gate.answer(choices.CONTINUE)
    refused = run._out_of_date()
    assert refused is not None
    assert "again, then decide" in refused["detail"]


def test_continuing_releases_the_held_step_and_rearms():
    run, gate, _narrator, _window = drive()
    gate.pause("mouse")
    released = threading.Event()
    threading.Thread(target=lambda: (gate.hold("press Save"), released.set()),
                     daemon=True).start()
    time.sleep(0.05)
    assert not released.is_set()
    gate.answer(choices.CONTINUE)
    assert released.wait(1)
    assert run._watcher.calls == ["rearm"]


def test_the_pause_dialog_button_puts_the_target_back_then_resumes():
    order = []
    run, gate, _narrator, window = drive(channel=Channel(order))
    run.target = object()
    gate.on_pause_change = lambda paused: (
        order.append("resumed") if not paused
        else run._on_pause_change(paused))
    gate.pause("mouse")
    assert window.calls[0][1].startswith("You used the mouse")
    window.choose(choices.CONTINUE)
    assert settle(lambda: not gate.paused(), 1.0)
    assert order == ["focus", "resumed"]


def test_a_question_goes_to_the_dialog_with_the_watcher_disarmed():
    order = []
    run, gate, _narrator, window = drive(choices.STEP_BY_STEP,
                                         Channel(order))
    run.target = object()
    answered = {}
    asking = threading.Thread(
        target=lambda: answered.update(answer=gate.ask("press Save")),
        daemon=True)
    asking.start()
    assert settle(lambda: window.calls)
    assert window.calls == [("ask", "I will press Save")]
    assert run._watcher.calls == ["disarm"]
    window.choose(choices.CONTINUE)
    asking.join(1)
    assert answered["answer"] == choices.CONTINUE
    assert order == ["focus"]
    assert run._watcher.calls == ["disarm", "rearm"]


def test_a_take_over_leaves_the_target_to_the_take_over_box():
    order = []
    run, gate, _narrator, window = drive(choices.STEP_BY_STEP,
                                         Channel(order))
    run.target = object()
    answered = {}
    threading.Thread(
        target=lambda: answered.update(answer=gate.ask("press Save")),
        daemon=True).start()
    assert settle(lambda: window.calls)
    window.choose(choices.TAKE_OVER)
    assert settle(lambda: answered)
    assert answered["answer"] == choices.TAKE_OVER
    assert order == []


def test_a_drive_with_no_dialog_does_not_start():
    run = runs.Run(FakeNarrator(), None, "a task")
    with pytest.raises(RuntimeError, match="no window"):
        run.begin()


def test_a_drive_that_cannot_watch_does_not_start(monkeypatch):
    class Refused:
        def __init__(self, *_a, **_kw):
            pass

        def start(self):
            raise RuntimeError("The system would not let Self Drive watch.")

    monkeypatch.setattr(runs.system, "PresenceWatcher", Refused)
    narrator = FakeNarrator()
    run = runs.Run(narrator, None, "a task", window=FakeDriveWindow())
    with pytest.raises(RuntimeError, match="has not started"):
        run.begin()
    assert run._gate is None
    assert narrator.said == []


def test_nothing_ticks_while_paused(monkeypatch):
    ticks = []
    monkeypatch.setattr(drivers.sounds, "play_heartbeat_full",
                        lambda: ticks.append(1))
    driver = drivers.Driver()
    driver._narrator = FakeNarrator()
    driver._run = FakeRun()
    driver._run._paused = True
    driver._busy = True
    driver._last_think_tick = 0.0
    driver._maybe_tick()
    assert ticks == []


def _escape(dialog):
    escape = wx.KeyEvent(wx.wxEVT_CHAR_HOOK)
    escape.SetKeyCode(wx.WXK_ESCAPE)
    dialog._on_key(escape)


@pytest.mark.usefixtures("no_focus")
def test_escape_skips_a_step_and_passes_one_choice_on(app):
    chosen = []
    dialog = drive_dialog.DriveDialog(
        drive_dialog.STEP_TITLE, "I will press Buy now",
        drive_dialog._STEP_BUTTONS, choices.SKIP, chosen.append)
    assert dialog.GetTitle() == "Self Drive"
    assert set(dialog.buttons) == {choices.CONTINUE, choices.SKIP,
                                   choices.TAKE_OVER, choices.ABORT}
    _escape(dialog)
    dialog.answer(choices.ABORT)
    assert chosen == [choices.SKIP]


@pytest.mark.usefixtures("no_focus")
def test_escape_continues_a_pause(app):
    chosen = []
    dialog = drive_dialog.DriveDialog(
        drive_dialog.PAUSE_TITLE, "You pressed a key.",
        drive_dialog._PAUSE_BUTTONS, choices.CONTINUE, chosen.append)
    assert dialog.GetTitle() == "Self Drive paused"
    assert choices.SKIP not in dialog.buttons
    _escape(dialog)
    assert chosen == [choices.CONTINUE]


@pytest.mark.usefixtures("no_focus")
def test_return_presses_the_focused_button_not_the_default(app, monkeypatch):
    chosen = []
    dialog = drive_dialog.DriveDialog(
        drive_dialog.PAUSE_TITLE, "You pressed a key.",
        drive_dialog._PAUSE_BUTTONS, choices.CONTINUE, chosen.append)
    monkeypatch.setattr(wx.Window, "FindFocus",
                        staticmethod(lambda: dialog.buttons[choices.TAKE_OVER]))
    enter = wx.KeyEvent(wx.wxEVT_CHAR_HOOK)
    enter.SetKeyCode(wx.WXK_RETURN)
    dialog._on_key(enter)
    assert chosen == [choices.TAKE_OVER]


@pytest.mark.usefixtures("no_focus")
def test_the_text_is_read_as_the_dialog_opens(app):
    # Static text straight on the dialog, one per line, which JAWS reads on
    # opening only as a direct child; Continue first, so focus lands there.
    dialog = drive_dialog.DriveDialog(
        drive_dialog.PAUSE_TITLE, "You pressed a key.\nThe task: a task.",
        drive_dialog._PAUSE_BUTTONS, choices.CONTINUE, lambda _a: None)
    texts = [child for child in dialog.GetChildren()
             if isinstance(child, wx.StaticText)]
    assert [t.GetLabel() for t in texts] == ["You pressed a key.",
                                             "The task: a task."]
    assert texts[0].GetParent() is dialog
    assert dialog.GetDefaultItem() is dialog.continue_button
    dialog.Destroy()


def test_a_step_sent_during_a_pause_is_held_before_the_target_check():
    # The pause dialog is in front, so checking the target first would refuse
    # the step aloud in the middle of the pause.
    order = []

    class Gate:
        def hold(self, description=None):
            order.append("hold")

        def ask(self, description, always=False):
            return choices.CONTINUE

    class Front(Channel):
        def is_front(self, _target):
            order.append("front?")
            return True

    run = bare_run(Front(), gate=Gate(), target=object())
    run.act("type Eggs", lambda: ActionResult(True, MOVED, "typed"))
    assert order[:2] == ["hold", "front?"]
