"""A window an open makes during a drive becomes the target, so the steps after
it act on it rather than being refused against the window driven before."""

from helpers import FakeGate, QuietChannel, bare_run
from selfdrive.channel import MOVED, ActionResult, Target
from selfdrive.run import DONE


class Channel(QuietChannel):
    def __init__(self):
        self.listening = []

    def listen(self, target):
        self.listening.append(target)

    @staticmethod
    def launch(opened):
        return lambda: ActionResult(True, MOVED, "opened it", opened=opened)


def test_the_window_an_open_made_becomes_the_target():
    first = Target("1", "notes.txt - Notepad", "Notepad")
    second = Target("2", "Untitled - Notepad", "Notepad")
    run = bare_run(Channel(), gate=FakeGate(), target=first)
    out = run.do("open Notepad", run._channel.launch(second), guard=False)
    assert out["outcome"] == DONE
    assert run.target is second
    assert out["target"] == "Untitled - Notepad"
    # Its announcements are listened for, not the old window's.
    assert run._channel.listening == [second]


def test_an_open_that_found_no_window_leaves_the_target():
    first = Target("1", "notes.txt - Notepad", "Notepad")
    run = bare_run(Channel(), gate=FakeGate(), target=first)
    out = run.do("open Notepad", run._channel.launch(None), guard=False)
    assert run.target is first
    assert "target" not in out
