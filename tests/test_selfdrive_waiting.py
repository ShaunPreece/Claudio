"""`wait_for` watches the target until it does something.

  - IT ANSWERS THE MOMENT THE THING HAPPENS, not when a fixed wait runs out.
  - AN ANNOUNCEMENT CAN SATISFY IT: a notification may say the words without
    ever putting them on screen.
  - A NEW WINDOW FROM THE TARGET'S PROCESS ENDS ANY WAIT, since an error
    dialog sits outside the target's tree.
  - A WINDOW THAT CAN NO LONGER BE READ ENDS IT TOO, rather than burning the
    rest of the time on errors.
"""

from types import SimpleNamespace

import pytest

import helpers
from helpers import Clock, Screen
from selfdrive import tools, waiting
from selfdrive.channel import ActionResult, ChannelError, Target
from selfdrive.narrator import Aborted
from win.selfdrive import uia


def run(condition, heard=(), opened=(), seconds=10, stop=lambda: None):
    clock = Clock()
    heard = list(heard)
    opened = list(opened)
    waited = waiting.watch(
        condition,
        heard=lambda: [heard.pop(0)] if heard else [],
        new_windows=lambda: [opened.pop(0)] if opened else [],
        seconds=seconds, stop=stop, sleep=clock.sleep, clock=clock,
    )
    return waited


def test_text_that_appears_ends_the_wait_at_once():
    screen = Screen(["Sending"], ["Sending"], ["Error: mailbox full"])
    waited = run(waiting.TextShown(screen.lines, "error"))
    assert waited.found == "it appeared: Error: mailbox full"
    assert waited.elapsed == pytest.approx(2 * waiting.POLL)


def test_text_that_never_appears_runs_out_of_time():
    screen = Screen(["Sending"])
    condition = waiting.TextShown(screen.lines, "sent")
    waited = run(condition, seconds=3)
    assert waited.found is None
    assert waited.elapsed >= 3
    assert condition.missed() == "no line says 'sent'"


def test_gone_waits_for_the_text_to_disappear():
    screen = Screen(["Loading messages"], ["Inbox, 3 unread"])
    waited = run(waiting.TextShown(screen.lines, "loading", gone=True))
    assert waited.found == "no line says 'loading' any more"


def test_an_announcement_carrying_the_text_counts():
    screen = Screen(["Inbox"])
    waited = run(waiting.TextShown(screen.lines, "sent"),
                 heard=["Message sent"])
    assert waited.found == "the app announced it: 'Message sent'"
    # Quoted in `found`, so not given a second time.
    assert waited.heard == []


def test_an_unrelated_announcement_is_kept_but_does_not_end_it():
    screen = Screen(["Inbox"], ["Inbox", "Sent"])
    waited = run(waiting.TextShown(screen.lines, "sent"), heard=["Refreshing"])
    assert waited.found.startswith("it appeared")
    assert waited.heard == ["Refreshing"]


def test_a_control_that_changes_is_quoted_as_it_now_reads():
    readings = iter(["button 'Send'", "button 'Send'", "button 'Sending'"])
    waited = run(waiting.ControlChanged(lambda: next(readings), 4))
    assert waited.found == "number 4 changed. It now reads:\nbutton 'Sending'"


def test_any_change_quotes_what_is_new_and_what_went():
    screen = Screen(["42 unread", "Inbox"], ["82 unread", "Inbox"])
    waited = run(waiting.AnythingChanged(screen.lines))
    assert waited.found == "the window changed. New: 82 unread. Gone: 42 unread"


def test_any_announcement_is_a_change():
    screen = Screen(["Inbox"])
    waited = run(waiting.AnythingChanged(screen.lines), heard=["Refreshing"])
    assert waited.found == "the app announced: 'Refreshing'"


def test_a_new_window_ends_a_wait_for_text_and_says_why():
    screen = Screen(["Sending"])
    waited = run(waiting.TextShown(screen.lines, "sent"), opened=["Send failed"])
    assert waited.found.startswith("the app opened a new window: 'Send failed'")
    assert "no line says 'sent'" in waited.found


def test_a_new_window_is_the_change_when_waiting_for_anything():
    screen = Screen(["Inbox"])
    waited = run(waiting.AnythingChanged(screen.lines), opened=["Hydra"])
    assert waited.found == "the app opened a new window: 'Hydra'"


def test_a_window_that_closes_ends_the_wait():
    calls = {"n": 0}

    def lines(_containing):
        calls["n"] += 1
        if calls["n"] > 1:
            raise ChannelError("The window Hydra has closed since it was listed.")
        return ["Inbox"]

    waited = run(waiting.AnythingChanged(lines))
    assert waited.found.startswith("the window could no longer be read")


def test_a_window_closing_while_new_windows_are_counted_ends_the_wait():
    def gone():
        raise ChannelError("The window has closed.")

    waited = waiting.watch(
        waiting.TextShown(Screen(["Loading"]).lines, "Done"),
        heard=lambda: [], new_windows=gone, seconds=10, stop=lambda: None,
        sleep=lambda _s: None, clock=lambda: 0.0)
    assert "could no longer be read" in waited.found


def test_a_first_reading_that_fails_is_raised():
    def read():
        raise ChannelError("no number 9")

    with pytest.raises(ChannelError):
        run(waiting.ControlChanged(read, 9))


def test_stopping_the_run_stops_the_wait():
    screen = Screen(["Sending"])
    checks = {"n": 0}

    def stop():
        checks["n"] += 1
        if checks["n"] > 2:
            raise Aborted("stopped")

    with pytest.raises(Aborted):
        run(waiting.TextShown(screen.lines, "sent"), stop=stop)


def test_a_status_line_that_changes_is_quoted_as_it_now_reads():
    screen = Screen(["Status: 42 unread"], ["Status: 42 unread"],
                    ["Status: 82 unread"])
    waited = run(waiting.LineChanged(screen.lines, "status"))
    assert waited.found == "the line changed. It now reads: Status: 82 unread"


def test_a_status_line_that_never_changes_says_how_it_still_reads():
    screen = Screen(["Status: 42 unread"])
    condition = waiting.LineChanged(screen.lines, "status")
    waited = run(condition, seconds=2)
    assert waited.found is None
    assert condition.missed() == "the line still reads: Status: 42 unread"


def test_watching_a_line_that_is_not_there_is_refused_at_once():
    with pytest.raises(ChannelError, match="nothing to watch"):
        run(waiting.LineChanged(Screen(["Inbox"]).lines, "status"))


class Place:
    """A stand-in for `uia.Focus`."""

    def __init__(self, name, value=None):
        self.name = name
        self.value = value

    def same_control(self, other):
        return other is not None and other.name == self.name

    def describe(self):
        return f"list item '{self.name}'"


def places(*names):
    found = [Place(name) for name in names]
    return lambda: found.pop(0) if len(found) > 1 else found[0]


def test_focus_moving_ends_a_wait_for_focus():
    waited = run(waiting.FocusMoved(places("Second", "Second", "First")))
    assert waited.found == "focus moved to list item 'First'"


def test_focus_that_cannot_be_told_is_not_a_move():
    found = iter([Place("Second"), None, None])
    condition = waiting.FocusMoved(lambda: next(found, None))
    waited = run(condition, seconds=1)
    assert waited.found is None
    assert condition.missed() == "focus is still on list item 'Second'"


def test_focus_moving_is_a_change_when_waiting_for_anything():
    screen = Screen(["Inbox"])
    waited = run(waiting.AnythingChanged(screen.lines, places("Second", "First")))
    assert waited.found == "focus moved to list item 'First'"


def test_focus_landing_on_the_pressed_button_does_not_end_the_wait():
    # WinUI focuses a button as it is invoked; the dialog it opens takes focus
    # a moment later, and that is the change worth reporting.
    body = uia.Focus(1, "Body", "edit", "", None)
    button = uia.Focus(2, "Attach a file", "button", "", None, control=50000)
    picker = uia.Focus(3, "File name:", "edit", "", None)
    found = iter([body, button, button, picker])
    screen = Screen(["New email"])
    waited = run(waiting.AnythingChanged(
        screen.lines, lambda: next(found, picker),
        pressed=(50000, "Attach a file")))
    assert waited.found == "focus moved to edit 'File name:'"


# ---- the tool, wired to a channel ------------------------------------------


class FakeChannel:
    def __init__(self, screen, in_front=None):
        self._screen = screen
        self._in_front = in_front

    def lines(self, _target, containing=None):
        return self._screen.lines(containing)

    def windows_of(self, _target):
        return {}

    def window_in_front(self, _target):
        return self._in_front

    def focus_now(self, _target):
        return None

    def numbered(self, _target, _index):
        return None


class WaitingRun(helpers.ToolRun):
    """A tool's run that can be paused by the user's own key."""

    def __init__(self, channel, heard=()):
        super().__init__(channel, Target(1, "Hydra"), heard)
        self.waited_for = None
        # How many polls go by before the user's own key pauses the run.
        self.pause_after = None
        self.waited_out = 0

    def paused(self):
        if self.pause_after is None:
            return False
        self.pause_after -= 1
        return self.pause_after < 0 and not self.waited_out

    def wait_out_pause(self):
        self.waited_out += 1

    def wait(self, description, watch):
        self.waited_for = description
        return watch(lambda: None)


@pytest.fixture
def call_wait_for(monkeypatch):
    """Call the tool with time that moves only when the watch sleeps."""
    clock = Clock()
    real = waiting.watch
    monkeypatch.setattr(waiting, "watch", lambda *a, **k: real(
        *a, sleep=clock.sleep, clock=clock, **k))

    def call(run, **args):
        out = helpers.call_tool(
            run, "wait_for", {"description": "wait for the refresh", **args})
        return out["content"][0]["text"]
    return call


def test_a_pause_ends_the_wait_once_the_user_lets_it_carry_on(call_wait_for):
    # A wait that carried on through the pause would say nothing of a
    # take-over or a hand-back, and leave Claude silent until it timed out.
    run = WaitingRun(FakeChannel(Screen(["Refreshing"])))
    run.pause_after = 2
    said = call_wait_for(run, text="unread", seconds=30)
    assert run.waited_out == 1
    assert "paused the drive" in said
    assert "look again before you act" in said


def test_a_wait_with_no_pause_never_waits_one_out(call_wait_for):
    run = WaitingRun(FakeChannel(Screen(["Refreshing"], ["82 unread"])))
    call_wait_for(run, text="unread")
    assert run.waited_out == 0


def test_the_tool_reports_text_appearing_and_what_came_before(call_wait_for):
    run = WaitingRun(FakeChannel(Screen(["Refreshing"], ["82 unread"])),
                     heard=["Left over"])
    said = call_wait_for(run, text="unread")
    assert run.waited_for == "wait for the refresh"
    assert said.startswith("Before the wait, the app announced: 'Left over'.")
    assert "it appeared: 82 unread." in said


def test_an_answer_announced_before_the_wait_ends_it_unsaid(call_wait_for):
    run = WaitingRun(FakeChannel(Screen(["Inbox"])),
                     heard=["Back online. You are in your INBOX folder."])
    said = call_wait_for(run, text="back online")
    assert run.waited_for is None
    assert said.startswith("Before the wait, the app announced: 'Back online.")
    assert said.endswith("so there was no wait.")


def test_any_announcement_before_a_wait_for_any_change_answers_it(call_wait_for):
    run = WaitingRun(FakeChannel(Screen(["Inbox"])), heard=["Refreshed"])
    said = call_wait_for(run)
    assert run.waited_for is None
    assert "the app announced: 'Refreshed'" in said


def test_a_window_already_in_front_answers_a_wait_for_any_change(call_wait_for):
    # The question opened between the last step and the wait, so it is not
    # new to the watch, which would otherwise sit out its time under it.
    run = WaitingRun(FakeChannel(Screen(["Ready"]), in_front="Approval required"))
    said = call_wait_for(run)
    assert run.waited_for is None
    assert "already has a window open in front: 'Approval required'" in said


def test_a_window_already_in_front_does_not_end_a_wait_for_text(call_wait_for):
    # Its words are read as part of the target, so the text can still come.
    run = WaitingRun(FakeChannel(Screen(["Saving"], ["Saved"]), in_front="Progress"))
    said = call_wait_for(run, text="saved")
    assert "it appeared: Saved." in said


def test_the_tool_says_what_was_missed_when_time_runs_out(call_wait_for):
    run = WaitingRun(FakeChannel(Screen(["Refreshing"])))
    said = call_wait_for(run, text="unread", seconds=2)
    assert said.startswith("Nothing happened in")
    assert "no line says 'unread'" in said


def test_the_tool_refuses_two_conditions_together(call_wait_for):
    said = call_wait_for(WaitingRun(FakeChannel(Screen(["x"]))), text="x", number=3)
    assert "one of text, number or focus" in said


def test_the_tool_watches_a_line_change(call_wait_for):
    run = WaitingRun(FakeChannel(Screen(["Status: 42 unread"], ["Status: 82 unread"])))
    said = call_wait_for(run, text="status", changes=True)
    assert "the line changed. It now reads: Status: 82 unread." in said


# ---- an action's own wait --------------------------------------------------

class ActingChannel(FakeChannel):
    """A channel whose button press changes what the screen shows next."""

    def __init__(self, screen):
        super().__init__(screen)
        self.pressed = []

    def activate(self, _target, number):
        self.pressed.append(number)
        return ActionResult(None, "no evidence", "activated Refresh")


class ActingRun(WaitingRun):
    """Performs whatever is put through it, or skips it."""

    def __init__(self, channel, skip=False, heard=()):
        super().__init__(channel, heard)
        self.skip = skip

    def act(self, description, perform, _always=False, _needs=None):
        if not self.skip:
            return super().act(description, perform, _always)
        self.steps.append(description)
        return {"outcome": "skipped", "detail": "The user skipped this action."}


@pytest.fixture
def call_tool(monkeypatch):
    """Call an acting tool with time that moves only when the watch sleeps."""
    clock = Clock()
    real = waiting.watch
    monkeypatch.setattr(tools, "time", SimpleNamespace(monotonic=clock))
    monkeypatch.setattr(waiting, "watch", lambda *a, **k: real(
        *a, sleep=clock.sleep, clock=clock, **k))

    def call(run, name, **args):
        return helpers.call_tool(run, name, args)["content"][0]["text"]
    return call


def test_a_press_times_what_follows_it(call_tool):
    screen = Screen(["Refreshing"], ["Refreshing"], ["Inbox"])
    run = ActingRun(ActingChannel(screen))
    said = call_tool(run, "activate", number=4, description="press Refresh",
                     until={"text": "refreshing", "gone": True})
    assert run.channel.pressed == [4]
    assert "Then, 1.0 seconds after it was sent, no line says 'refreshing' " \
           "any more." in said


def test_a_wait_that_cannot_be_watched_does_nothing(call_tool):
    run = ActingRun(ActingChannel(Screen(["Inbox"])))
    said = call_tool(run, "activate", number=4, description="press Refresh",
                     until={"gone": True})
    assert said.startswith("Nothing was done.")
    assert run.channel.pressed == []


def test_a_skipped_press_has_no_wait(call_tool):
    run = ActingRun(ActingChannel(Screen(["Refreshing"])), skip=True)
    said = call_tool(run, "activate", number=4, description="press Refresh",
                     until={"text": "refreshing", "gone": True})
    assert said == "skipped. The user skipped this action."


def test_a_press_the_wait_proves_is_not_called_unknown(call_tool):
    screen = Screen(["Refreshing"], ["Refreshing"], ["Inbox"])
    run = ActingRun(ActingChannel(screen))
    said = call_tool(run, "activate", number=4, description="press Refresh",
                     until={"text": "refreshing", "gone": True})
    assert said.startswith("Sent (activated Refresh). Then,")
    assert "no way to tell" not in said


def test_a_press_the_wait_does_not_prove_stays_unknown(call_tool):
    run = ActingRun(ActingChannel(Screen(["Refreshing"])))
    said = call_tool(run, "activate", number=4, description="press Refresh",
                     until={"text": "refreshing", "gone": True, "seconds": 1})
    assert "no way to tell" in said


def test_an_instant_announcement_ends_the_wait(call_tool):
    # Said while the key is still being pressed, before the first poll: the
    # watch is armed before the action, so it is not lost.
    run = ActingRun(ActingChannel(Screen(["Inbox"])),
                    heard=["Refreshing all your inboxes."])
    said = call_tool(run, "activate", number=4, description="press Refresh",
                     until={"text": "refreshing"})
    assert "the app announced it: 'Refreshing all your inboxes.'" in said


@pytest.mark.parametrize("until, spoken", [
    ({"text": "Up to date"}, "press Refresh, and wait for 'Up to date'"),
    ({"text": "Loading", "gone": True},
     "press Refresh, and wait for 'Loading' to go"),
    ({"text": "Status", "changes": True},
     "press Refresh, and wait for the 'Status' line to change"),
    ({"focus": True}, "press Refresh, and wait for focus to move"),
    ({}, "press Refresh, and wait for the result"),
])
def test_the_wait_is_said_with_the_step(call_tool, until, spoken):
    run = ActingRun(ActingChannel(Screen(["Inbox"])))
    call_tool(run, "activate", number=4, description="press Refresh.",
              until={**until, "seconds": 1})
    assert run.steps == [spoken]


def test_a_wait_already_in_the_description_is_not_said_twice(call_tool):
    run = ActingRun(ActingChannel(Screen(["Inbox"])))
    call_tool(run, "activate", number=4,
              description="press Refresh and wait for it to finish",
              until={"text": "Up to date", "seconds": 1})
    assert run.steps == ["press Refresh and wait for it to finish"]


class FrontRun:
    """A run whose target comes forward with focus wherever `focus` says."""

    def __init__(self, focus):
        target = Target("7", "Notepad")
        self.channel = type("C", (), {
            "list_targets": staticmethod(lambda: [target]),
            "focus_now": staticmethod(lambda _t: focus),
        })()

    def look(self, fn, *args):
        return fn(*args)

    def open_target(self, target, description):
        return {"outcome": "done", "detail": "It is now at the front."}


def _choose(run):
    out = helpers.call_tool(
        run, "choose_target",
        {"key": "7", "description": "bring Notepad to the front"})
    return out["content"][0]["text"]


def test_bringing_a_window_forward_says_where_focus_landed():
    # Notepad can come forward with focus on its File menu, where keys pressed
    # straight after this would land: the result says so without being asked.
    said = _choose(FrontRun(uia.Focus(1, "File", "menu item", "", False)))
    assert said.endswith("Keyboard focus is on menu item 'File', closed.")


def test_focus_that_cannot_be_read_says_to_look_first():
    assert "look before pressing any key" in _choose(FrontRun(None))


class ClosingChannel(ActingChannel):
    """A press that closes the target and opens a window in its place."""

    def __init__(self, screen):
        super().__init__(screen)
        self.closed = False

    def activate(self, _target, number):
        self.closed = True
        return ActionResult(True, "moved",
                            "pressed New Document, and the window closed.",
                            opened=Target(2, "Untitled 2"))

    def lines(self, _target, containing=None):
        if self.closed:
            raise ChannelError("The window Open has closed.")
        return super().lines(_target, containing)


def test_a_press_that_moves_the_target_does_not_watch_the_old_window(
        call_tool):
    run = ActingRun(ClosingChannel(Screen(["Open"])))
    said = call_tool(run, "activate", number=35,
                     description="press New Document", until={"text": "x"})
    assert "pressed New Document" in said
    assert "could no longer be read" not in said
