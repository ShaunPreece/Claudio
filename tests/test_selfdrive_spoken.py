"""A Self Drive answered by voice, with the voice key or the listen lock.

  - THE DIALOG'S BUTTONS ARE PRESSED: a spoken answer reaches the gate the
    way a press does, through the dialog open at the time.
  - ONLY COMMANDS ACT. The listen lock hears the whole room, so other words
    are answered with a reminder of what to say, never taken as an
    instruction. "Take over" or "no" leads an instruction.
  - A SPOKEN INSTRUCTION STANDS IN FOR THE TAKE OVER BOX, which never opens.
  - THE NEXT STEP WAITS WHILE THE USER TALKS, so "wait" lands before it.
"""

import threading

import pytest

from helpers import FakeNarrator, settle, wired_run
from selfdrive import choices
from selfdrive import run as runs
from voice.commands import DRIVE_NO, DRIVE_PAUSE, drive_command


# ---- the words ------------------------------------------------------------

@pytest.mark.parametrize("said, command", [
    ("Continue.", (choices.CONTINUE, "")),
    ("Okay, continue.", (choices.CONTINUE, "")),
    ("Yes.", (choices.CONTINUE, "")),
    ("Skip that.", (choices.SKIP, "")),
    ("Stop.", (choices.ABORT, "")),
    ("Stop the drive.", (choices.ABORT, "")),
    ("Wait.", (DRIVE_PAUSE, "")),
    ("Hold on.", (DRIVE_PAUSE, "")),
    ("No.", (DRIVE_NO, "")),
    ("Take over.", (choices.TAKE_OVER, "")),
    ("Takeover.", (choices.TAKE_OVER, "")),
    ("Take over, open Documents instead.",
     (choices.TAKE_OVER, "open Documents instead.")),
    ("No, use the other folder.", (choices.TAKE_OVER, "use the other folder.")),
    # Room talk, which the listen lock hears as well.
    ("Put the kettle on.", None),
    ("No problem.", None),
    ("Nothing to see here.", None),
])
def test_what_is_said_to_a_drive(said, command):
    assert drive_command(said) == command


# ---- a run spoken to ----------------------------------------------------------

class Narrator(FakeNarrator):
    def __init__(self):
        super().__init__()
        self.hushed = 0

    def hush(self):
        self.hushed += 1

    def abort(self):
        pass


class Channel:
    acts = True

    def focus(self, _target):
        pass

    def is_front(self, _target):
        return True

    def heard(self):
        return []

    def heard_settled(self):
        return []


def wired(mode=choices.STEP_BY_STEP):
    boxes = []
    run, gate, narrator, window = wired_run(
        Channel(), mode, "tidy the backups folder", narrator=Narrator(),
        target=object(),
        on_take_over=lambda prompt: boxes.append(prompt) or "typed")
    return run, gate, narrator, window, boxes


def asked(run, window):
    """Start a step that asks, and return what it will hand back."""
    result = {}

    def step():
        result["out"] = run.act("press Delete on the old backups",
                                lambda: pytest.fail("the step was taken"))

    threading.Thread(target=step, daemon=True).start()
    assert settle(lambda: window.choose is not None)
    return result


def test_continue_said_at_a_question_presses_continue():
    run, gate, _narrator, window, _boxes = wired()
    result = {}
    threading.Thread(target=lambda: result.update(
        answer=gate.ask("press Save")), daemon=True).start()
    assert settle(lambda: window.choose is not None)
    run.spoken_to(drive_command("Continue."))
    assert settle(lambda: result)
    assert result["answer"] == choices.CONTINUE
    assert ("answered", choices.CONTINUE) in window.calls


def test_no_on_its_own_at_a_question_skips():
    run, _gate, _narrator, window, _boxes = wired()
    result = asked(run, window)
    run.spoken_to(drive_command("No."))
    assert settle(lambda: result)
    assert result["out"]["outcome"] == runs.SKIPPED


def test_an_instruction_at_a_question_is_the_take_over_without_its_box():
    run, _gate, _narrator, window, boxes = wired()
    result = asked(run, window)
    run.spoken_to(drive_command("Take over, delete last week's one instead."))
    assert settle(lambda: result)
    assert result["out"]["outcome"] == runs.TAKEN_OVER
    assert "delete last week's one instead" in result["out"]["detail"]
    assert boxes == []


def test_take_over_on_its_own_opens_the_box():
    run, _gate, _narrator, window, boxes = wired()
    result = asked(run, window)
    run.spoken_to(drive_command("Take over."))
    assert settle(lambda: result)
    assert len(boxes) == 1
    assert "typed" in result["out"]["detail"]


def test_room_talk_at_a_question_is_answered_with_what_to_say():
    run, gate, narrator, window, _boxes = wired()
    asked(run, window)
    run.spoken_to(drive_command("Put the kettle on."))
    assert narrator.said[-1] == runs.Run.SPOKEN_HINT_ASKING
    assert gate.asking() and window.choose is not None
    window.answer(choices.SKIP)


def test_wait_said_while_running_pauses():
    run, gate, _narrator, window, _boxes = wired(choices.SUPERVISED)
    run.spoken_to(drive_command("Wait."))
    assert gate.paused()
    assert window.calls[0][0] == "pause"
    assert window.calls[0][1].startswith("You said wait")
    run.spoken_to(drive_command("Continue."))
    assert settle(lambda: not gate.paused())


def test_an_instruction_while_running_goes_to_claude_with_no_dialog():
    run, gate, _narrator, window, boxes = wired(choices.SUPERVISED)
    run.spoken_to(drive_command("No, use the other folder."))
    assert settle(lambda: not gate.paused())
    assert run.take_pending_message() == "use the other folder."
    assert window.calls == [] and boxes == []
    # The step Claude planned before is refused, so it reads the words.
    assert run._out_of_date() is not None


def test_an_instruction_while_paused_resumes_with_it():
    run, gate, _narrator, window, boxes = wired(choices.SUPERVISED)
    gate.pause("keyboard")
    run.spoken_to(drive_command("Take over, open Documents instead."))
    assert settle(lambda: not gate.paused())
    assert run.take_pending_message() == "open Documents instead."
    assert boxes == []


def test_stop_said_while_running_stops_the_run():
    run, gate, _narrator, _window, _boxes = wired(choices.SUPERVISED)
    run.spoken_to(drive_command("Stop."))
    assert gate.aborted()


def test_a_step_waits_while_the_user_talks():
    run, gate, narrator, _window, _boxes = wired(choices.SUPERVISED)
    run.user_speaking()
    assert narrator.hushed == 1
    held = threading.Event()
    threading.Thread(target=lambda: (gate.hold(), held.set()),
                     daemon=True).start()
    assert not held.wait(0.3)
    run.spoken_to(drive_command("Continue."))
    assert held.wait(1)


def _cut_short(gate, narrator, by):
    """Announce a step whose line `by` cuts short, let it go, and return what
    was said and whether the step was heard out."""
    said, outcome = [], []

    def announce(text, **_kwargs):
        said.append(text)
        if len(said) == 1:
            by()

    narrator.announce = announce
    step = threading.Thread(
        target=lambda: outcome.append(gate.announce_step("press Tab")),
        daemon=True)
    step.start()
    return said, outcome, step


def test_a_line_the_users_talking_cut_short_is_said_again():
    _run, gate, narrator, _window, _boxes = wired(choices.UNATTENDED)
    said, outcome, step = _cut_short(gate, narrator, gate.user_speaking)
    assert settle(lambda: said)
    gate.user_spoke()
    step.join(2)
    assert len(said) == 2 and outcome == [True]


def test_a_line_a_pause_cut_short_is_not_said_again():
    """The step is refused after the pause, so its line would promise what
    is not done."""
    _run, gate, narrator, _window, _boxes = wired(choices.UNATTENDED)
    said, outcome, step = _cut_short(gate, narrator,
                                     lambda: gate.pause("keyboard"))
    assert settle(gate.paused)
    gate.resume()
    step.join(2)
    assert len(said) == 1 and outcome == [False]


def test_speech_that_comes_to_nothing_lets_the_step_go(monkeypatch):
    run, gate, _narrator, _window, _boxes = wired(choices.SUPERVISED)
    monkeypatch.setattr(runs.Run, "RECOGNITION_GRACE_S", 0.1)
    run.user_speaking()
    run.user_quiet()
    held = threading.Event()
    threading.Thread(target=lambda: (gate.hold(), held.set()),
                     daemon=True).start()
    assert held.wait(1)
