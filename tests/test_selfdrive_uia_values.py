"""What UI Automation reports back: a value as one line, a set field judged by
what it reads back, an action whose state does not change, and the strings it
hands over.

A FIELD THAT READS BACK WHAT WAS PUT IN IS PROOF, so the model is not sent to
look again after every field it fills.
"""

import pytest

from win.selfdrive import uia


def test_a_reported_value_is_one_line():
    assert uia._one_line("First line\rSecond line", 80) == (
        "First line Second line")


def test_a_reported_value_keeps_its_tabs_and_spaces():
    assert uia._one_line("testing.\t\tone  two") == "testing.\t\tone  two"


def test_indentation_around_a_line_break_is_folded_with_it():
    assert uia._one_line("  Sign in\n        to continue\r\n") == (
        "Sign in to continue")


class Field:
    def __init__(self, value):
        self._value = value

    def value(self):
        return self._value


ADDRESS = "someone@example.com"


@pytest.mark.parametrize("put, held, landed", [
    (ADDRESS, ADDRESS, True),
    # WinUI reports a line break as a bare CR.
    ("first\nsecond", "first\rsecond", True),
    (ADDRESS, "someone@example", None),
    # A password box reads back empty whatever it holds.
    (ADDRESS, "", None),
    (ADDRESS, None, None),
])
def test_a_set_field_is_judged_by_what_the_field_reads_back(
        monkeypatch, put, held, landed):
    # The budget is only spent where the value never arrives, so shorten it
    # rather than wait it out in the suite.
    monkeypatch.setattr(uia, "_SETTLE_FOR", 0)
    what, got = uia._read_back(Field(held), "To", put)
    assert got is landed
    if held and landed is None:
        assert f"it now reads '{held}'" in what


def test_a_value_chromium_publishes_late_is_waited_for(monkeypatch):
    # SetValue returns before Chromium has published the new value, so a
    # single read answers with the old text and calls a change that worked a
    # failure.
    monkeypatch.setattr(uia, "_SETTLE_POLL", 0)

    class Late(Field):
        def __init__(self, was, becomes):
            super().__init__(was)
            self._reads = 0
            self._becomes = becomes

        def value(self):
            self._reads += 1
            return self._value if self._reads < 3 else self._becomes

    what, got = uia._read_back(Late("Report", ADDRESS), "To", ADDRESS)
    assert got is True
    assert what == "put the text into To, which now reads it"


def act_on_unchanged(monkeypatch, action, state=0):
    """act_on where the control's state is the same before and after."""
    acted = uia.Acted(True, state, state, action)
    unproved = uia._Unproved("Ann", acted)
    calls = iter([unproved, state])
    monkeypatch.setattr(uia, "_with_element",
                        lambda *_args, **_kwargs: next(calls))
    return uia.act_on(7, 1)


def test_a_selection_that_is_never_reported_is_not_a_refusal(monkeypatch):
    # A web table cell can be selected and still answer "not selected" for
    # ever, so "doing it again is the right answer" can never come true.
    what, landed = act_on_unchanged(monkeypatch, uia.SELECT)
    assert landed is None
    assert what == ("chose Ann, but it does not report being selected, "
                    "and some web lists and tables never do")


def test_a_toggle_that_did_not_move_is_still_a_refusal(monkeypatch):
    # A checkbox has to flip, so an unchanged one is proof the command was
    # lost.
    what, landed = act_on_unchanged(monkeypatch, uia.TOGGLE)
    assert landed is False
    assert "Doing it again is the right answer here" in what


class TreeItem:
    """A tree item that can be chosen, closed or with nothing to open."""

    def __init__(self, expanded):
        self.expanded = expanded

    def name(self):
        return "Inbox"

    def control_type(self):
        return 50024

    def select(self):
        return uia.Acted(True, 0, 1, uia.SELECT)

    def toggle(self):
        raise AssertionError("a chosen item is not pressed as well")

    def state_of(self, _pattern_id, _slot):
        return self.expanded


def test_a_chosen_tree_item_that_stays_closed_says_so():
    what, landed = uia._operate(TreeItem(0), None)
    assert landed is True
    assert what == ("chose Inbox, which now reads as selected, and is still "
                    "closed: the Right arrow key opens it")


@pytest.mark.parametrize("expanded", [1, uia._LEAF_NODE, None])
def test_a_tree_item_with_nothing_closed_says_only_that_it_was_chosen(expanded):
    what, _landed = uia._operate(TreeItem(expanded), None)
    assert what == "chose Inbox, which now reads as selected"


class Expandable:
    """An element answering ExpandCollapse in a given state, recording which
    action it was asked for."""

    open_or_close = uia._Element.open_or_close

    def __init__(self, state):
        self.state = state
        self.asked = None

    def state_of(self, pattern_id, slot):
        assert (pattern_id, slot) == (uia.PATTERN_EXPAND_COLLAPSE, 5)
        return self.state

    def _act_through(self, action):
        self.asked = action
        return uia.Acted(True, self.state, 1 - min(self.state, 1), action)


@pytest.mark.parametrize("state, asked", [
    (0, uia.EXPAND),
    (1, uia.COLLAPSE),
    # PartiallyExpanded: a tree item with some children showing.
    (2, uia.COLLAPSE),
])
def test_activate_opens_what_is_closed_and_closes_what_is_open(state, asked):
    element = Expandable(state)
    element.open_or_close()
    assert element.asked is asked


def test_closing_an_open_dropdown_is_reported_as_closed():
    acted = Expandable(1).open_or_close()
    assert uia._judge("Colour theme", acted) == (
        "closed Colour theme, which now reads as closed", True)


def test_a_close_that_did_not_land_is_a_refusal(monkeypatch):
    # A dropdown that will not close has to move if the command arrived, so
    # an unmoved one is worth doing again, as an open that did not land is.
    what, landed = act_on_unchanged(monkeypatch, uia.COLLAPSE, state=1)
    assert landed is False
    assert what.startswith("closed Ann, but it still reads as open")


def test_an_empty_bstr_is_still_freed(monkeypatch):
    import ctypes
    freed = []

    class Oleaut:
        @staticmethod
        def SysFreeString(out):
            freed.append(ctypes.cast(out, ctypes.c_void_p).value)

    monkeypatch.setattr(uia, "_oleaut32", Oleaut)
    empty = ctypes.create_unicode_buffer("")
    out = ctypes.c_wchar_p(ctypes.addressof(empty))
    assert uia._take_bstr(out) == ""
    assert freed == [ctypes.addressof(empty)]
    assert uia._take_bstr(ctypes.c_wchar_p()) == ""
    assert len(freed) == 1
