"""`read` gives the words in a window, which `look` leaves out.

The case it exists for: a status line whose automation name is a label
("Status"), so the name never changes while the words on screen do. Only the
text pattern has them.
"""

import pytest

from helpers import FakeAutomation, UiaTree
from selfdrive import reading
from selfdrive.reading import CUT_SHORT, shortened
from win.selfdrive import uia


BUTTON, EDIT, LINK, TEXT, DOCUMENT = 50000, 50004, 50005, 50020, 50030


class FakeElement:
    def __init__(self, control, name="", text=None, value=None,
                 password=False, identity=None, children=False, inside=()):
        # The runtime ids of the elements that hold this one, nearest first.
        self.inside = inside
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
    monkeypatch.setattr(uia, "_has_ancestor",
                        lambda element, identity, _walker, depth:
                        identity in element.inside[:depth])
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
    window[:] = [FakeElement(LINK, "Home", identity=(1,)),
                 FakeElement(TEXT, "Home", identity=(2,), inside=[(1,)])]
    assert uia.read_text(1).lines == ["link 'Home'"]


def test_cells_that_say_the_same_are_all_read(window):
    window[:] = [FakeElement(TEXT, words, identity=(n,))
                 for n, words in enumerate(("0", "0", "5"))]
    assert uia.read_text(1).lines == ["0", "0", "5"]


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


def test_a_line_longer_than_the_reading_is_cut_and_says_so(window):
    window[:] = [FakeElement(DOCUMENT, "Log", text="word " * 100)]
    found = uia.read_text(1, limit=30)
    assert found.cut
    assert found.lines[0].startswith("Log: word")
    assert found.lines[0].endswith("...")


def test_words_far_into_a_long_text_are_found_and_shown(window):
    window[:] = [
        FakeElement(DOCUMENT, "Log", text="word " * 1000 + "Error 5 here"),
        FakeElement(EDIT, "Notes", value="word " * 100 + "error 6 here"),
    ]
    found = uia.read_text(1, containing="error", limit=1000)
    assert "Error 5 here" in found.lines[0]
    assert found.cut
    found = uia.read_text(1, containing="error 6", limit=1000)
    assert "error 6 here" in found.lines[0]


@pytest.mark.parametrize("text, limit, words, said", [
    ("abcdef", 6, None, "abcdef"),
    ("abcdef", 3, None, "abc..."),
    ("abcdef", 3, "ab", "abc..."),
    ("abcdef", 3, "EF", "...def"),
    ("abcdef", 3, "z", "abc..."),
])
def test_a_shortened_text_keeps_the_words_wanted(text, limit, words, said):
    assert shortened(text, limit, words) == said


def test_a_control_too_long_to_read_in_full_says_so():
    said = uia._describe_whole(
        FakeElement(DOCUMENT, "Log", text="x" * (uia.CONTROL_TEXT_LIMIT + 1)))
    assert CUT_SHORT in said


def test_reading_by_number_gives_everything_in_full():
    long_text = "word " * 1000
    element = FakeElement(EDIT, "Notes", text=long_text, value="word")
    said = uia._describe_whole(element)
    assert said.startswith("the edit 'Notes'")
    assert f"Text: {long_text}" in said
    assert CUT_SHORT not in said


def test_words_near_the_end_of_a_long_text_box_are_found():
    """Edge gives a long box's value cut short of its text."""
    log = [f"Line {n} {'heron' if n in (7, 2990) else 'quiet'}"
           for n in range(1, 3001)]
    said = uia._describe_whole(
        FakeElement(EDIT, "Log", value="\n".join(log[:600]),
                    text="\n".join(log)), reading.SEARCHED_TEXT)
    assert reading.control(said, "heron") == (
        "the edit 'Log'\nLine 7 heron\nLine 2990 heron")


def test_a_long_value_is_cut_as_its_text_is():
    said = uia._describe_whole(
        FakeElement(EDIT, "Log", value="x" * (uia.CONTROL_TEXT_LIMIT + 9)))
    assert len(said) < uia.CONTROL_TEXT_LIMIT + 200
    assert CUT_SHORT in said


@pytest.mark.parametrize("value_lines, text_lines", [(100, 300), (300, 100)])
def test_a_text_box_cut_two_ways_is_read_once(value_lines, text_lines):
    """Edge ends a long box's value and its text at different places."""
    log = [f"Line {n}: quiet" for n in range(1, 301)]
    said = uia._describe_whole(FakeElement(
        EDIT, "Log", value="\n".join(log[:value_lines]) + "\nLi",
        text="\n".join(log[:text_lines])))
    assert said.count("Line 12: quiet") == 1
    assert "Line 300: quiet" in said


def test_a_level_that_starts_the_text_is_still_read():
    said = uia._describe_whole(
        FakeElement(BUTTON, "Basket", value="5", text="50 items"))
    assert "Value: 5\n" in said
    assert "Text: 50 items" in said


def test_reading_a_password_by_number_reads_nothing():
    element = FakeElement(EDIT, "Password", value="hunter2", password=True)
    assert "hunter2" not in uia._describe_whole(element)
