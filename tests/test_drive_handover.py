"""How a drive ends: back to the user's window, or, when it has left them
in the app to type something only they should, left there. Runs on both
systems, unlike the Self Drive tests written against Windows' half."""

import foreground
from helpers import FakeNarrator
from selfdrive import run as runs
from selfdrive import system
from selfdrive.channel import MOVED, ActionResult, Target


class Giver:
    """A handback channel that records the window it was asked to bring
    forward."""

    acts = True

    def __init__(self):
        self.focused = []

    def focus(self, target):
        self.focused.append(target.key)
        return ActionResult(True, MOVED, "It is now at the front.")

    def target_for(self, handle, title):
        return Target(handle, title)


def _run(monkeypatch, narrator, giver):
    monkeypatch.setattr(foreground, "window_title", lambda _handle: "Claudio")
    monkeypatch.setattr(foreground, "window_exists", lambda _handle: True)
    run = runs.Run(narrator, system.RehearsalChannel(), "sign in",
                   handback_channel=giver)
    run._user_window = 111
    return run


def test_a_drive_gives_the_users_window_back(monkeypatch):
    giver = Giver()
    _run(monkeypatch, FakeNarrator(), giver)._restore_user()
    assert giver.focused == ["111"]


def test_a_drive_that_leaves_the_user_in_the_app_gives_nothing_back(
        monkeypatch):
    # Left in a password field to type it, the user would lose the field if
    # the drive took them back to the conversation.
    giver = Giver()
    narrator = FakeNarrator()
    run = _run(monkeypatch, narrator, giver)
    run.leave_user_here()
    run._restore_user()
    assert giver.focused == []
    assert narrator.said == []
