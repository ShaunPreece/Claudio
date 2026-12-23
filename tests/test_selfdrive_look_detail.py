"""`look` gives what a screen reader speaks after a control's name.

  - THE SHORTCUT, ACCESS KEY AND HELP TEXT come with each control, so a drive
    can check them the way a screen reader user hears them.
  - THE AUTOMATION ID is kept only where it is a handle: a Win32 dialog numbers
    every control, and a long generated id says nothing a number does not.
  - THE FOCUSED CONTROL IS MARKED, and a focused edit box says which line the
    caret is on.
  - A NARROWED READING KEEPS THE WHOLE WINDOW'S NUMBERS, since those are what
    activate and see work from, whether it was narrowed by words (containing)
    or to one part of the window (within).
  - A LONG READING POINTS AT READ, which is the better tool for words.
"""

import pytest

from helpers import UiaArray, control_list
from selfdrive.channel import ChannelError, Target
from win.selfdrive import desktop, uia


BUTTON, EDIT = 50000, 50004


class FakeElement:
    def __init__(self, name="", shortcut="", access_key="", help_text="",
                 automation_id="", focused=False, caret=None):
        self._name = name
        self._shortcut = shortcut
        self._access_key = access_key
        self._help_text = help_text
        self._automation_id = automation_id
        self._focused = focused
        self._caret = caret

    def enabled(self):
        return True

    def offscreen(self):
        return False

    def accelerator_key(self):
        return self._shortcut

    def access_key(self):
        return self._access_key

    def help_text(self):
        return self._help_text

    def automation_id(self):
        return self._automation_id

    def has_focus(self):
        return self._focused

    def bounding_rect(self):
        return None

    def caret_line(self, limit):
        return None if self._caret is None else self._caret[:limit]

    def state_of(self, _pattern, _slot):
        return None

    def value(self):
        return None

    def is_password(self):
        return False

    def release(self):
        pass


@pytest.fixture
def window(monkeypatch):
    """The actionable walk, as (element, control type) pairs."""
    found = []
    monkeypatch.setattr(uia, "_actionable", lambda _hwnd: (
        (element, control, element._name, (position,))
        for position, (element, control) in enumerate(found, 1)))
    return found


def described(window):
    return [item.describe() for item in uia.read_window(1)]


def test_shortcut_access_key_and_help_are_given(window):
    window[:] = [(FakeElement("Send", shortcut="Ctrl+Enter", access_key="Alt+S",
                              help_text="Sends the message"), BUTTON)]
    assert described(window) == [
        "1: button 'Send', shortcut Ctrl+Enter, access key Alt+S, "
        "help 'Sends the message'"]


def test_help_that_repeats_the_name_is_left_out(window):
    window[:] = [(FakeElement("Send", help_text="Send"), BUTTON)]
    assert described(window) == ["1: button 'Send'"]


@pytest.mark.parametrize("automation_id, shown", [
    ("SendButton", True),
    ("1001", False),          # a Win32 resource id
    ("Send", False),          # the same as the name
    ("x" * 61, False),        # generated
])
def test_an_id_is_shown_only_when_it_is_a_handle(window, automation_id, shown):
    window[:] = [(FakeElement("Send", automation_id=automation_id), BUTTON)]
    assert (f"id '{automation_id}'" in described(window)[0]) is shown


def test_the_focused_edit_box_says_where_the_caret_is(window):
    window[:] = [
        (FakeElement("To", focused=False, caret="ignored"), EDIT),
        (FakeElement("Message", focused=True, caret="Dear Sam,\r\n"), EDIT),
    ]
    assert described(window) == [
        "1: edit 'To'",
        "2: edit 'Message' (has focus), caret on the line 'Dear Sam,'",
    ]


def test_a_focused_button_has_no_caret(window):
    window[:] = [(FakeElement("Send", focused=True, caret="Send"), BUTTON)]
    assert described(window) == ["1: button 'Send' (has focus)"]


def test_a_control_says_its_state():
    found = uia.Found(3, "Flag it", 50002, True, state="not checked")
    assert found.describe() == "3: checkbox 'Flag it', not checked"


# ---- asking for less --------------------------------------------------------

def listed(index, name, control=BUTTON, **detail):
    """One control of a reading, identified by its number: a `Scope` in these
    tests holds the numbers it covers."""
    detail.setdefault("identity", (index,))
    return uia.Found(index, name, control, enabled=True, **detail)


@pytest.mark.parametrize("words, matches", [
    ("flag", True),            # the name
    ("FLAG", True),            # ignoring case
    ("button", True),          # the role
    ("ctrl+g", True),          # the shortcut
    ("checked", True),         # what it says about itself
    ("1", False),              # never the number
    ("trash", False),
])
def test_a_control_is_matched_by_what_it_says_about_itself(words, matches):
    item = listed(1, "Flag", shortcut="Ctrl+G", state="checked")
    assert item.mentions(words) is matches


def looking(monkeypatch, items, containing=None, within=None, scope=None,
            limit=300):
    """A look at a window whose controls are `items`."""
    channel = desktop.RehearsalChannel()
    monkeypatch.setattr(channel, "_hwnd", lambda _target: 1)
    monkeypatch.setattr(uia, "read_window", lambda _hwnd, scope, containing:
                        control_list(*items, scope=scope, containing=containing,
                                 limit=limit))
    monkeypatch.setattr(desktop.win32gui, "GetWindowText", lambda _hwnd: "Hydra")
    monkeypatch.setattr(uia, "scope_in", lambda _hwnd, _within: scope)
    return channel.describe(Target(1, "Hydra"), containing, within)


def reading(*args, **kwargs):
    return looking(*args, **kwargs).text


def part(label, numbers):
    """The window's part a `within` found, holding the controls `listed`
    numbered."""
    return uia.Scope(label, {(number,) for number in numbers})


def test_look_narrowed_keeps_the_numbers_of_the_whole_window(monkeypatch):
    items = [listed(1, "Inbox"), listed(2, "Flag"), listed(3, "Delete")]
    text = reading(monkeypatch, items, "flag")
    assert "1 of the 3 things that can be acted on mention 'flag'" in text
    assert "2: button 'Flag'" in text
    assert "Delete" not in text


def test_look_narrowed_to_nothing_is_not_an_unreadable_window(monkeypatch):
    # `empty` sends the run off to drive by pictures and the mouse, which a
    # window that reads perfectly well must not do.
    result = looking(monkeypatch, [listed(1, "Inbox")], "flag")
    assert result.empty is False
    assert "None of the 1 things that can be acted on mention 'flag'" in result.text


def test_look_narrows_before_its_limit(monkeypatch):
    # A control past the limit of a whole reading is still found by its words.
    items = [listed(n, f"Row {n}") for n in range(1, 10)]
    text = reading(monkeypatch, items, "row 9", limit=2)
    assert "9: button 'Row 9'" in text
    assert "1 of the 9 things" in text
    assert "THERE ARE MORE" not in text


def test_a_look_that_is_cut_says_there_is_more(monkeypatch):
    items = [listed(n, f"Row {n}") for n in range(1, 10)]
    text = reading(monkeypatch, items, limit=2)
    assert "2 things that can be acted on, by number. THERE ARE MORE" in text
    assert "Row 3" not in text


def test_look_without_words_says_nothing_about_narrowing(monkeypatch):
    text = reading(monkeypatch, [listed(1, "Inbox"), listed(2, "Flag")])
    assert "2 things can be acted on, by number:" in text
    assert "containing" not in text


def test_look_within_a_dialog_lists_only_its_controls(monkeypatch):
    items = [listed(n, name) for n, name in enumerate(
        ("Inbox", "A message", "Another message", "Save", "Cancel"), 1)]
    text = reading(monkeypatch, items, within="dialog",
                   scope=part("the dialog 'Settings'", (4, 5)))
    assert ("2 of the 5 things that can be acted on are in the dialog "
            "'Settings', by number:") in text
    assert "4: button 'Save'" in text
    assert "A message" not in text


def test_look_within_and_containing_narrow_together(monkeypatch):
    items = [listed(1, "Inbox"), listed(2, "Save"), listed(3, "Cancel")]
    text = reading(monkeypatch, items, containing="save", within="focus",
                   scope=part("the group 'Account'", (2, 3)))
    assert ("1 of the 3 things that can be acted on are in the group "
            "'Account' and mention 'save', by number:") in text
    assert "Look again without within or containing to see them." in text


def test_a_window_with_no_such_part_is_said_and_still_listed(monkeypatch):
    text = reading(monkeypatch, [listed(1, "Inbox")], within="dialog")
    assert "No dialog is open in this window, so this is all of it." in text
    assert "1 things can be acted on, by number:" in text


def test_within_only_takes_the_words_it_knows(monkeypatch):
    with pytest.raises(ChannelError) as refusal:
        reading(monkeypatch, [listed(1, "Inbox")], within="the dialog")
    assert "within can only be dialog or focus" in str(refusal.value)


def test_a_long_reading_points_at_read(monkeypatch):
    items = [listed(n, f"Message {n}") for n in range(1, 40)]
    text = reading(monkeypatch, items)
    assert "read with containing is usually the better tool" in text
    assert "look again with within" in text


def test_a_narrowed_reading_is_not_told_to_narrow_again(monkeypatch):
    items = [listed(n, f"Message {n}") for n in range(1, 40)]
    text = reading(monkeypatch, items, within="dialog",
                   scope=part("the dialog 'Mail'", range(1, 40)))
    assert "read with containing is usually the better tool" in text
    assert "within" not in text.split("better tool")[1]


def test_a_short_reading_is_left_alone(monkeypatch):
    text = reading(monkeypatch, [listed(1, "Inbox"), listed(2, "Flag")])
    assert "better tool" not in text


class _RawOnlyWindow:
    """A window whose dialog is not a control element, like a WinUI flyout's
    'Pop-up': only a raw-view search finds it."""

    def __init__(self, dialogs):
        self._dialogs = dialogs

    def find_all(self, _condition):
        return UiaArray()

    def find_all_raw(self, _condition):
        return UiaArray(self._dialogs)


def test_the_dialog_is_found_in_the_raw_view_and_the_last_one_wins(monkeypatch):
    monkeypatch.setattr(uia, "automation", lambda: type(
        "Automation", (), {"dialog_condition": lambda self: object()})())
    window = _RawOnlyWindow(["Pop-up", "Rename folder"])
    assert uia._topmost_dialog(window) == "Rename folder"
