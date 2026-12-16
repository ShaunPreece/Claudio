"""A step is checked to still apply once its question has been answered.

  - UNCHANGED goes ahead.
  - FOCUS MOVED is put back, and the step goes ahead only once it is back.
  - THE FIELD'S TEXT CHANGED, or the caret moved before typing, refuses.
  - ENTER, SPACE OR A CLICK in the app refuses: it may have done the step.
  - A SPOT OFF A PICTURE is followed when it moved, and refuses when lost.
  - A STEP NOBODY WAS ASKED ABOUT is not checked at all.
  - THE RUN reads before the question opens, and a refusal is said aloud
    and stops the steps planned behind it.
"""

import threading

import numpy as np

from helpers import settle, wired_run
from selfdrive import choices
from selfdrive.applies import Needs
from selfdrive.channel import MOVED, ActionResult


class Focus:
    """Stands in for a focus reading: identity, role, name, value, caret."""

    def __init__(self, identity="email", name="Email", role="edit", value="",
                 column=0):
        self.identity = identity
        self.name = name
        self.role = role
        self.value = value
        self.length = len(value)
        self.column = column

    def same_control(self, other):
        return other is not None and self.identity == other.identity

    def label(self):
        return f"{self.role} '{self.name}'"


class Channel:
    """Answers focus and pictures from lists, one item per reading."""

    acts = True

    def __init__(self, focus=(), pictures=(), refocus_works=True):
        self.readings = list(focus)
        self.pictures = list(pictures)
        self.refocus_works = refocus_works
        self.refocused = []
        self.order = []

    def focus_now(self, _target):
        if len(self.readings) > 1:
            return self.readings.pop(0)
        return self.readings[0]

    def refocus(self, _target, focus):
        self.refocused.append(focus.name)
        if self.refocus_works:
            self.readings = [focus]
        return self.refocus_works

    def pixels(self, _target):
        return self.pictures.pop(0) if self.pictures else None

    def pid_of(self, _target):
        return 7

    def focus(self, _target):
        self.order.append("focus")

    def is_front(self, _target):
        return True

    def heard(self):
        return []

    def heard_settled(self):
        return []


def checked(needs, channel, acted=(), touched=False):
    needs.read_before(channel, "target")
    return needs.check(channel, "target", list(acted), touched)


def test_an_unchanged_field_goes_ahead():
    channel = Channel([Focus()])
    assert checked(Needs(caret=True), channel) is None
    assert channel.refocused == []


def test_focus_that_moved_is_put_back():
    channel = Channel([Focus(), Focus("password", "Password")])
    assert checked(Needs(focus=True), channel) is None
    assert channel.refocused == ["Email"]


def test_focus_that_cannot_be_put_back_refuses():
    channel = Channel([Focus(), Focus("password", "Password")],
                      refocus_works=False)
    why = checked(Needs(focus=True), channel)
    assert "focus moved from edit 'Email' to edit 'Password'" in why


def test_a_rebuilt_control_with_the_same_role_and_name_is_the_same():
    channel = Channel([Focus("old id"), Focus("new id")])
    assert checked(Needs(focus=True), channel) is None
    assert channel.refocused == []


def test_text_changed_in_the_field_refuses():
    channel = Channel([Focus(), Focus(value="someone@")])
    assert "the text in edit 'Email' changed" in checked(Needs(focus=True),
                                                       channel)


def test_a_moved_caret_refuses_typing_but_not_a_key():
    moved = [Focus(value="abc", column=3), Focus(value="abc", column=0)]
    assert "the cursor in edit 'Email' moved" in checked(
        Needs(caret=True), Channel(list(moved)))
    assert checked(Needs(focus=True), Channel(list(moved))) is None


def test_enter_in_the_app_refuses_whatever_the_step():
    why = checked(Needs(), Channel([Focus()]), acted=["Enter"])
    assert "the user pressed Enter in the app" in why


def test_a_step_never_asked_about_is_not_checked():
    channel = Channel([Focus(), Focus(value="changed")])
    assert Needs(focus=True).check(channel, "target", ["Enter"], True) is None


def picture(grey):
    grey = grey.astype(np.uint8)
    return grey.shape[1], grey.shape[0], np.stack(
        [grey, grey, grey, grey], axis=2).tobytes()


def test_a_spot_that_scrolled_is_followed():
    page = np.random.default_rng(3).integers(0, 256, (600, 400))
    needs = Needs(points=[(200, 150), (100, 250)])
    channel = Channel(pictures=[picture(page[100:400]), picture(page[140:440])])
    assert checked(needs, channel) is None
    assert needs.points == [(200, 110), (100, 210)]


def test_a_spot_that_is_gone_refuses():
    page = np.random.default_rng(4).integers(0, 256, (900, 400))
    channel = Channel(pictures=[picture(page[0:300]), picture(page[500:800])])
    assert "what was at 200, 150 is no longer there" in checked(
        Needs(points=[(200, 150)]), channel)


def test_no_picture_refuses_only_if_the_user_used_the_app():
    assert checked(Needs(points=[(5, 5)]), Channel()) is None
    assert "could not be photographed" in checked(
        Needs(points=[(5, 5)]), Channel(), touched=True)


# ---- in the run ------------------------------------------------------------


def asking_run(channel):
    run, _gate, narrator, window = wired_run(
        channel, choices.STEP_BY_STEP, "fill the form", target=object())
    return run, window, narrator


def answer_with(run, window, action, before=None):
    """Answer the question once it is up, after `before` has had its say."""
    def answer():
        settle(lambda: window.calls)
        if before is not None:
            before()
        window.choose(action)

    threading.Thread(target=answer, daemon=True).start()


def test_the_run_reads_before_asking_and_goes_ahead_when_nothing_changed():
    channel = Channel([Focus()])
    run, window, _narrator = asking_run(channel)
    needs = Needs(caret=True)
    performed = []
    answer_with(run, window, choices.CONTINUE)
    out = run.act("type the address", lambda: performed.append(1) or
                  ActionResult(True, MOVED, "typed"), needs=needs)
    assert needs.read
    assert out["outcome"] == "done"
    assert performed == [1]
    # The answer brings the target back before the step.
    assert channel.order == ["focus"]


def test_the_run_refuses_aloud_and_holds_the_steps_behind():
    channel = Channel([Focus()])
    run, window, narrator = asking_run(channel)
    answer_with(run, window, choices.CONTINUE,
                before=lambda: setattr(run._watcher, "input",
                                       (["Space"], True)))
    performed = []
    out = run.act("press Like", lambda: performed.append(1),
                  needs=Needs())
    assert out["outcome"] == "refused"
    assert "pressed Space in the app" in out["detail"]
    assert performed == []
    assert any("Something changed" in line for line in narrator.said)
    behind = run.act("press Next", lambda: performed.append(2))
    assert behind["outcome"] == "refused"
    assert performed == []
