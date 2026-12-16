"""A number from `look` is acted on only while it still names the same control.

A page that is still loading renumbers the list after a look, so the number
handed to `activate` can point at something else by the time it is used. The
check runs in the same walk as the action, and a number no look gave out is
refused before anything is touched. A control that has only moved, or whose
name has only gained or lost a state, is followed rather than refused.
"""

import pytest

from selfdrive.channel import ChannelError
from win.selfdrive import native, uia


BUTTON, TAB = 50000, 50019


class FakeElement:
    def __init__(self, name=""):
        self.name = name

    def release(self):
        pass


@pytest.fixture
def tree(monkeypatch):
    """Stand in for the walk with a fixed list of (control type, name)."""
    controls = []

    def walk(_hwnd):
        for position, (control, name) in enumerate(controls, 1):
            yield FakeElement(name), control, name, (position,)

    monkeypatch.setattr(uia, "_actionable", walk)
    return controls


def test_the_same_control_is_acted_on(tree):
    tree[:] = [(TAB, "Home"), (BUTTON, "Play")]
    done = []
    uia._with_element(1, 2, done.append, expect=(BUTTON, "Play"))
    assert len(done) == 1


def test_a_different_control_is_refused_and_named(tree):
    tree[:] = [(TAB, "Home"), (BUTTON, "More actions")]
    done = []
    with pytest.raises(uia.Renumbered) as refused:
        uia._with_element(1, 2, done.append, expect=(TAB, "Subscriptions"))
    assert done == []
    message = str(refused.value)
    assert "Nothing was done" in message
    assert "the tab item 'Subscriptions'" in message
    assert "the button 'More actions'" in message


def test_a_renamed_control_is_refused(tree):
    # Same role, different name: the role alone does not make it the same one.
    tree[:] = [(BUTTON, "Pause")]
    with pytest.raises(uia.Renumbered):
        uia._with_element(1, 1, lambda _e: None, expect=(BUTTON, "Play"))


def test_a_control_that_became_available_is_the_same_one(tree):
    # An app that keeps a disabled control focusable says so in its name.
    tree[:] = [(BUTTON, "Set as default account")]
    done = []
    uia._with_element(1, 1, done.append,
                      expect=(BUTTON, "Set as default account, unavailable"))
    assert [element.name for element in done] == ["Set as default account"]


def test_a_control_that_moved_is_followed(tree):
    tree[:] = [(TAB, "Home"), (BUTTON, "New"), (BUTTON, "Play")]
    done = []
    uia._with_element(1, 2, done.append, expect=(BUTTON, "Play"))
    assert [element.name for element in done] == ["Play"]


def test_a_control_that_moved_to_an_earlier_number_is_followed(tree):
    tree[:] = [(BUTTON, "Play"), (TAB, "Home")]
    done = []
    uia._with_element(1, 3, done.append, expect=(BUTTON, "Play"))
    assert [element.name for element in done] == ["Play"]


def test_a_control_that_moved_is_refused_when_two_match(tree):
    tree[:] = [(TAB, "Home"), (BUTTON, "Delete"), (BUTTON, "Delete")]
    with pytest.raises(uia.Renumbered, match="several"):
        uia._with_element(1, 1, lambda _e: None, expect=(BUTTON, "Delete"))


def test_a_name_that_only_starts_the_same_is_a_different_control(tree):
    tree[:] = [(BUTTON, "Playlist")]
    with pytest.raises(uia.Renumbered):
        uia._with_element(1, 1, lambda _e: None, expect=(BUTTON, "Play"))


def test_a_number_no_look_gave_out_is_refused():
    channel = native.NativeChannel()
    with pytest.raises(ChannelError, match="Look first"):
        channel._expected(1234, 5)
    channel._numbered[1234] = {5: (BUTTON, "Play")}
    assert channel._expected(1234, 5) == (BUTTON, "Play")
    with pytest.raises(ChannelError):
        channel._expected(1234, 6)
