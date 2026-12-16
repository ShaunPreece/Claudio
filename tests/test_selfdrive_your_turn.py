"""The user's turn in a field (`Run.your_turn`, the `your_turn` tool).

  - THE TURN ENDS WHEN FOCUS MOVES TO ANOTHER CONTROL OF THE TARGET, and not
    while the target is behind another app: the user may be fetching a
    password.
  - THE WATCHER LETS THE TURN'S KEYS THROUGH, and is back to normal however
    the turn ends.
  - WHAT THE FIELD HOLDS REACHES CLAUDE AND NEVER THE LOG: it is kept out of
    the step's detail, which is logged.
  - ESCAPE PAUSES. Continue puts the user back in the field, and a take
    over ends the turn with their instruction.
  - THE TURN STARTS BEFORE "YOUR TURN" IS SAID, so a key typed during the
    line goes into the field.
  - ENTER OR A CLICK IN THE TURN MAKES CLAUDE LOOK AGAIN, since either can
    submit a form.
  - A REHEARSAL HANDS NOTHING OVER.
"""

import threading

import pytest

from helpers import FakeWatcher, call_tool, settle, wired_run
from selfdrive import choices
from selfdrive import run as runs
from selfdrive.channel import MOVED, NOT_SENT, ActionResult, Target
from selfdrive.channel import Channel as RealChannel


class Focus:
    """Stands in for a system focus reading."""

    def __init__(self, identity, name, role="edit"):
        self.identity = identity
        self.name = name
        self.role = role

    def same_control(self, other):
        return other is not None and self.identity == other.identity

    def describe(self):
        return f"{self.role} '{self.name}'"


FIELD = Focus(1, "Password")
NEXT = Focus(2, "Sign in", "button")
SECRET = "It is a password field, so what is in it is not read."  # noqa: S105


class Channel:
    """Focus readings in turn, the last one repeated."""

    acts = True

    def __init__(self, focuses, on_focus_now=None):
        self.focuses = list(focuses)
        self.on_focus_now = on_focus_now
        self.focused = []

    def focus_field(self, target, index):
        self.focused.append(index)
        return ActionResult(True, MOVED, "focus is in the edit 'Password'.")

    def focus_now(self, _target):
        if self.on_focus_now is not None:
            self.on_focus_now()
        if len(self.focuses) > 1:
            return self.focuses.pop(0)
        return self.focuses[0]

    focus_left = RealChannel.focus_left

    def read(self, _target, index):
        return f"the edit 'Password'\n{SECRET}"

    def closed(self, _target):
        return False

    def is_front(self, _target):
        return True

    def focus(self, _target):
        pass

    def heard(self):
        return []

    def heard_settled(self):
        return []


class Rehearsing(Channel):
    acts = False

    def focus_field(self, target, index):
        return ActionResult(False, NOT_SENT, "Rehearsal mode: not performed.")


def wired(channel):
    return wired_run(channel, choices.UNATTENDED, "sign in",
                     target=Target("1", "Sign in"))


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(runs.Run, "TURN_POLL", 0.01)


def test_the_turn_ends_when_focus_moves_on_and_says_where():
    run, _gate, narrator, _window = wired(Channel([FIELD, FIELD, NEXT]))
    step = run.your_turn("the password", 4)
    assert run.channel.focused == [4]
    assert narrator.aloud == ["Your turn: the password. Tab away when done."]
    assert step["outcome"] == runs.DONE and step["landed"] is True
    assert "button 'Sign in'" in step["detail"]
    assert run._watcher.turns == [True, False]
    # Heard the moment the user leaves the field, before Claude decides.
    assert narrator.cues == ["drive_turn_done"]


def test_a_turn_waits_while_the_target_is_behind():
    # None is the target reading no focus: the user is in another app.
    run, *_ = wired(Channel([FIELD, None, None, FIELD, NEXT]))
    step = run.your_turn("the password", 4)
    assert "button 'Sign in'" in step["detail"]
    assert run.channel.focuses == [NEXT]


def test_the_field_read_back_reaches_claude_but_not_the_detail():
    run, *_ = wired(Channel([FIELD, NEXT]))
    step = run.your_turn("the password", 4)
    assert SECRET in step["contents"]
    assert SECRET not in step["detail"]


def test_the_tool_gives_claude_the_field_read_back():
    run, *_ = wired(Channel([FIELD, NEXT]))
    out = call_tool(run, "your_turn", {"number": 4, "field": "the password"})
    text = out["content"][0]["text"]
    assert text.startswith("Done (The user's turn in the password is over")
    assert SECRET in text
    # A field that does not fit what it asks for goes back to the user.
    assert "hand the same field back with your_turn" in text


def test_enter_in_the_turn_makes_claude_look_again():
    run, *_ = wired(Channel([FIELD, NEXT]))

    class Pressed(FakeWatcher):
        def turn(self, on):
            super().turn(on)
            if not on:
                self.input = (["Space", "Enter"], True)

    run._watcher = Pressed()
    step = run.your_turn("the password", 4)
    assert "They pressed Enter" in step["detail"]
    assert "Space" not in step["detail"]
    assert run._out_of_date() is not None


def test_typing_alone_leaves_the_plan_standing():
    run, *_ = wired(Channel([FIELD, NEXT]))

    class Typed(FakeWatcher):
        def turn(self, on):
            super().turn(on)
            if not on:
                self.input = (["Space", "Backspace"], True)

    run._watcher = Typed()
    run.your_turn("the password", 4)
    assert run._out_of_date() is None


def _escape_once(gate_box):
    """A focus reading that presses Escape the first time it is asked."""
    def escape():
        if not gate_box.get("pressed"):
            gate_box["pressed"] = True
            gate_box["gate"].pause("keyboard")
    return escape


def _turn_in_thread(run):
    answered = {}
    turn = threading.Thread(
        target=lambda: answered.update(step=run.your_turn("the password", 4)),
        daemon=True)
    turn.start()
    return turn, answered


def test_continue_after_escape_puts_the_user_back_in_their_turn():
    box = {}
    run, gate, narrator, window = wired(
        Channel([FIELD, FIELD, NEXT], on_focus_now=_escape_once(box)))
    box["gate"] = gate
    turn, answered = _turn_in_thread(run)
    assert settle(lambda: window.calls)
    assert window.calls[0][0] == "pause"
    turn.join(0.2)
    assert turn.is_alive()
    window.choose(choices.CONTINUE)
    turn.join(2)
    step = answered["step"]
    assert "button 'Sign in'" in step["detail"]
    assert run.channel.focused == [4, 4]
    assert "Back to your turn: the password." in narrator.aloud
    # Typing in the field after Continue leaves Claude's plan standing.
    assert run._out_of_date() is None
    assert "interfered" not in step
    assert run._watcher.turns == [True, False]


def test_a_take_over_during_the_turn_ends_it_with_the_instruction():
    box = {}
    run, gate, _narrator, window = wired(
        Channel([FIELD], on_focus_now=_escape_once(box)))
    box["gate"] = gate
    run._on_take_over = lambda _prompt: "use the other card"
    turn, answered = _turn_in_thread(run)
    assert settle(lambda: window.calls)
    window.choose(choices.TAKE_OVER)
    turn.join(2)
    assert "took over" in answered["step"]["detail"]
    assert run.take_pending_message() == "use the other card"
    assert run._watcher.turns == [True, False]


def test_the_turn_starts_before_it_is_announced():
    # A key typed while the line is said goes into the field, not a pause.
    run, _gate, narrator, _window = wired(Channel([FIELD, NEXT]))
    order = []
    run._watcher.turn = lambda on: order.append(("turn", on))
    narrator.announce = lambda text, **_kw: order.append(("said", text))
    run.your_turn("the password", 4)
    assert order[:2] == [("turn", True),
                         ("said", "Your turn: the password. Tab away when "
                                  "done.")]


def test_a_rehearsal_hands_nothing_over():
    run, _gate, narrator, _window = wired(Rehearsing([FIELD]))
    step = run.your_turn("the password", 4)
    assert step["landed"] is False
    assert run._watcher.turns == []
    assert narrator.aloud == []


@pytest.mark.parametrize("given, said", [
    ("Create a password, at least 8 characters with a number. Tab out when "
     "done.", "Create a password, at least 8 characters with a number"),
    ("the card security code, then press Tab", "the card security code"),
    ("the Table number", "the Table number"),
    ("the password.", "the password"),
])
def test_a_closing_sentence_on_tabbing_is_not_said_twice(given, said):
    assert runs._without_finish(given) == said


def test_the_pause_window_says_continue_goes_back_to_the_field():
    box = {}
    run, gate, _narrator, window = wired(
        Channel([FIELD, FIELD, NEXT], on_focus_now=_escape_once(box)))
    box["gate"] = gate
    turn, _answered = _turn_in_thread(run)
    assert settle(lambda: window.calls)
    text = window.calls[0][1]
    assert text.startswith("You pressed Escape during your turn")
    assert text.endswith("When you continue, you are back in the password.")
    window.choose(choices.CONTINUE)
    turn.join(2)
    assert "looks at the window again" in run._pause_text()
