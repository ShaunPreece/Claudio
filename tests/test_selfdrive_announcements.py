"""What the target announced reaches Claude, attributed to the right step.

The listening itself needs a real provider in another process and is checked
by hand; these cover what is done with what was heard.
"""

from helpers import UiaArray, bare_run
from selfdrive import reports
from selfdrive.channel import MOVED, ActionResult, ChannelError
from win.selfdrive import announcements


TEXT = 50020


def test_an_announcement_during_a_step_is_credited_to_it():
    said = reports.report({"outcome": "done", "landed": True, "detail": "pressed Save",
                          "heard": ["Saved"]})
    assert said == "Done (pressed Save). While it happened, the app announced: 'Saved'."


def test_an_announcement_during_a_step_is_evidence_it_did_something():
    said = reports.report({"outcome": "done", "landed": None,
                          "detail": "pressed enter", "heard": ["Message moved"]})
    assert said == ("Sent (pressed enter). While it happened, the app "
                    "announced: 'Message moved'.")


def test_a_late_announcement_is_not_credited_to_the_next_step():
    said = reports.report({"outcome": "done", "landed": True, "detail": "pressed Play",
                          "heard_before": ["Saved"], "heard": []})
    assert said.startswith("Before this step, the app announced: 'Saved'.")
    assert "While it happened" not in said


def test_silence_adds_nothing():
    step = {"outcome": "done", "landed": True, "detail": "pressed Save"}
    assert reports.report(dict(step, heard=[], heard_before=[])) == reports.outcome(step)


class Channel:
    """Hands out what it has been told was heard, a batch per call."""

    def __init__(self, batches, fail=False):
        self._batches = list(batches)
        self._fail = fail
        self.settled = False

    def heard(self):
        return self._batches.pop(0) if self._batches else []

    def heard_settled(self):
        self.settled = True
        return self.heard()

    def perform(self):
        if self._fail:
            raise ChannelError("refused")
        return ActionResult(True, MOVED, "pressed it")


def test_a_step_splits_what_was_heard_before_it_from_during_it():
    channel = Channel([["late"], ["now"]])
    out = bare_run(channel)._perform("press it", channel.perform)
    assert out["heard_before"] == ["late"]
    assert out["heard"] == ["now"]


def test_only_a_step_that_may_change_something_waits_for_an_answer():
    channel = Channel([[], ["Refreshed"]])
    out = bare_run(channel)._perform("press Refresh", channel.perform, settle=True)
    assert channel.settled
    assert out["heard"] == ["Refreshed"]
    channel = Channel([])
    bare_run(channel)._perform("press Tab", channel.perform)
    assert not channel.settled


def test_a_refused_step_still_hands_on_what_came_before():
    channel = Channel([["late"]], fail=True)
    out = bare_run(channel)._perform("press it", channel.perform)
    assert out["heard_before"] == ["late"]


class Region:
    """A live region as UIA hands it to the handler."""

    def __init__(self, text=None, name="", children=()):
        self._text, self._name, self._children = text, name, children

    def text(self, _limit):
        return self._text

    def cached_name(self):
        return self._name

    def find_all(self, _condition):
        return UiaArray(self._children)


class Child:
    def __init__(self, control, name):
        self._control, self._name = control, name

    def control_type(self):
        return self._control

    def name(self):
        return self._name

    def release(self):
        pass


def test_a_labelled_text_block_says_its_text_not_its_label():
    listener = announcements.Listener(0)
    assert listener._region_text(Region(text="Connected", name="Status")) == "Connected"


def test_a_web_live_region_says_the_text_below_it():
    listener = announcements.Listener(0)
    listener._everything = 1
    region = Region(children=[Child(TEXT, "Saved"), Child(50000, "Undo"),
                              Child(TEXT, "just now")])
    assert listener._region_text(region) == "Saved just now"
