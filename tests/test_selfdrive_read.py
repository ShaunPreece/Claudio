"""`read` gives the words in a window, which `look` leaves out.

The case it exists for: a status line whose automation name is a label
("Status"), so the name never changes while the words on screen do. Only the
text pattern has them.
"""

import pytest

from helpers import FakeAutomation, UiaTree
from win.selfdrive import uia


BUTTON, EDIT, LINK, TEXT, DOCUMENT = 50000, 50004, 50005, 50020, 50030


class FakeElement:
    def __init__(self, control, name="", text=None, value=None,
                 password=False, identity=None, children=False):
        self._children = children
        self._control = control
        self._name = name
        self._text = text
        self._value = value
        self._password = password
        self._identity = identity

    def control_type(self):
        return self._control

    def name(self):
        return self._name

    def text(self, limit):
        return None if self._text is None else self._text[:limit]

    def value(self):
        return self._value

    def is_password(self):
        return self._password

    def runtime_id(self):
        return self._identity

    def has_children(self):
        return self._children

    def release(self):
        pass


@pytest.fixture
def window(monkeypatch):
    """Stand in for UI Automation with a fixed list of elements."""
    tree = UiaTree([])
    monkeypatch.setattr(uia, "automation",
                        lambda: FakeAutomation({1: tree}))
    return tree.elements


def test_a_labelled_status_line_gives_its_words(window):
    window[:] = [FakeElement(TEXT, "Status", text="Connected to Wi-Fi")]
    assert uia.read_text(1).lines == ["Status: Connected to Wi-Fi"]


def test_text_that_is_its_own_name_is_said_once(window):
    window[:] = [FakeElement(TEXT, "Welcome", text="Welcome")]
    assert uia.read_text(1).lines == ["Welcome"]


def test_an_editor_document_is_read_and_a_web_page_is_not(window):
    # A RichEdit box is a childless document; a web page's document holds the
    # page, whose parts are read on their own.
    window[:] = [
        FakeElement(DOCUMENT, "Text editor", text="Dear Sam,\r\nThanks"),
        FakeElement(DOCUMENT, "Shop", text="the whole page", children=True),
    ]
    assert uia.read_text(1).lines == ["Text editor: Dear Sam, Thanks"]


def test_a_link_and_the_text_inside_it_are_one_line(window):
    window[:] = [FakeElement(LINK, "Home"), FakeElement(TEXT, "Home")]
    assert uia.read_text(1).lines == ["link 'Home'"]


def test_a_field_shows_its_value_but_never_a_password(window):
    window[:] = [
        FakeElement(EDIT, "Search", value="kettles"),
        FakeElement(EDIT, "Password", value="hunter2", password=True),
    ]
    assert uia.read_text(1).lines == [
        "edit 'Search', showing 'kettles'", "edit 'Password'",
    ]


def test_a_repeated_tree_is_read_once(window):
    # An open dropdown makes FindAll return the whole tree many times over.
    once = [FakeElement(BUTTON, "Play", identity=(1,)),
            FakeElement(TEXT, "Ready", identity=(2,))]
    window[:] = once * 3
    assert uia.read_text(1).lines == ["button 'Play'", "Ready"]


def test_containing_keeps_only_matching_lines(window):
    window[:] = [FakeElement(TEXT, "Saved"), FakeElement(TEXT, "Error: disk full")]
    assert uia.read_text(1, containing="ERROR").lines == ["Error: disk full"]


def test_the_limit_cuts_and_says_so(window):
    window[:] = [FakeElement(TEXT, f"line {n}") for n in range(100)]
    found = uia.read_text(1, limit=30)
    assert found.cut
    assert sum(len(line) + 1 for line in found.lines) <= 30


def test_reading_by_number_gives_everything_in_full():
    long_text = "word " * 1000
    element = FakeElement(EDIT, "Notes", text=long_text, value="word")
    said = uia._describe_whole(element)
    assert said.startswith("the edit 'Notes'")
    assert f"Text: {long_text}" in said


def test_reading_a_password_by_number_reads_nothing():
    element = FakeElement(EDIT, "Password", value="hunter2", password=True)
    assert "hunter2" not in uia._describe_whole(element)
