"""A press that opens a menu or a dialog is seen by where focus went.

A button has no state for `act_on` to read back, and a WinUI app never moves
the Win32 witness, so without a focus check a press that opened something
would report that nothing observable changed.
"""

import pytest

from selfdrive.channel import MOVED, NO_EVIDENCE, Target
from win.selfdrive import native, uia


BUTTON = next(control for control, role in uia.CONTROL_TYPES.items()
              if role == "button")
TARGET = Target(7, "Hydra")


MENU_ITEM = 50011


def place(name, role="button", dialog=None):
    return uia.Focus(name, name, role, "", None, dialog=dialog,
                     control=BUTTON if role == "button" else MENU_ITEM)


@pytest.fixture
def press(monkeypatch):
    """A NativeChannel pressing number 1, the button 'Move', with focus
    reading as `focus[0]` before the press and `focus[1]` after."""
    focus = []
    readings = []

    def focus_in(**_kwargs):
        readings.append(None)
        return focus[min(len(readings), len(focus)) - 1]

    monkeypatch.setattr(native, "_drain", lambda _hwnd: None)
    monkeypatch.setattr(native.win32gui, "IsWindow", lambda _hwnd: True)
    monkeypatch.setattr(native, "_witness", lambda _hwnd: ("same",))
    monkeypatch.setattr(native, "_PRESS_FOCUS_SETTLE", 0)
    monkeypatch.setattr(native.uia, "focus_in", focus_in)
    monkeypatch.setattr(native.uia, "act_on",
                        lambda _hwnd, _index, expect: ("activated Move", None))
    channel = native.NativeChannel()
    monkeypatch.setattr(channel, "_require_focus", lambda _target: 7)
    channel._numbered[7] = {1: (BUTTON, "Move")}
    return channel, focus


def test_focus_moving_into_a_menu_is_a_change(press):
    channel, focus = press
    focus[:] = [place("Reply"), place("Inbox", "menu item")]
    result = channel.activate(TARGET, 1)
    assert result.landed is True
    assert result.evidence == MOVED
    assert result.detail == ("activated Move, and focus moved to "
                             "menu item 'Inbox'.")


def test_focus_arriving_on_the_pressed_button_is_not_a_change(press):
    channel, focus = press
    focus[:] = [place("Reply"), place("Move")]
    result = channel.activate(TARGET, 1)
    assert result.landed is None
    assert result.evidence == NO_EVIDENCE
    # Still said, since a Tab sent next starts from there.
    assert result.detail == (
        "activated Move, but nothing observable changed apart from focus, "
        "which is now on button 'Move' itself.")


def test_a_button_that_toggles_is_still_the_pressed_button():
    focus = uia.Focus(1, "Mute", "toggle button", "", None, control=BUTTON)
    assert focus.is_on((BUTTON, "Mute"))
    assert not focus.is_on((MENU_ITEM, "Mute"))


def test_a_menu_that_takes_focus_after_the_pressed_button_is_seen(
        press, monkeypatch):
    channel, focus = press
    monkeypatch.setattr(native, "_PRESS_FOCUS_SETTLE", 5)
    monkeypatch.setattr(native, "_POLL", 0)
    focus[:] = [place("Reply"), place("Move"), place("Inbox", "menu item")]
    result = channel.activate(TARGET, 1)
    assert result.evidence == MOVED
    assert result.detail == ("activated Move, and focus moved to "
                             "menu item 'Inbox'.")


def test_focus_that_stays_put_falls_back_to_the_witness(press):
    channel, focus = press
    focus[:] = [place("Reply"), place("Reply")]
    result = channel.activate(TARGET, 1)
    assert result.landed is None
    assert "nothing observable changed" in result.detail


def test_ticking_the_focused_checkbox_is_a_change():
    # Space on a checkbox leaves focus, name and value alone: only the
    # Toggle state shows it landed.
    before = uia.Focus(1, "Flag it", "checkbox", "", None, toggled=0)
    after = uia.Focus(1, "Flag it", "checkbox", "", None, toggled=1)
    assert native._focus_changed(before, after)
    assert after.describe() == "checkbox 'Flag it', checked"
    assert not native._focus_changed(after, after)


@pytest.mark.parametrize("field, before, after", [
    # A button that renames itself, such as Mute becoming Unmute.
    ("name", "Mute", "Unmute"),
    # Space on a radio button, or Ctrl+Space on a list item.
    ("selected", False, True),
    # An arrow on a slider or a spin box.
    ("level", 40.0, 45.0),
    # Up or Down in a document.
    ("caret_line", "First line", "Second line"),
    # Shift+arrow in text.
    ("selection", None, "Hello"),
])
def test_a_change_that_leaves_focus_on_the_control_is_seen(field, before, after):
    def reading(value):
        focus = uia.Focus(1, "Control", "control", "", None)
        setattr(focus, field, value)
        return focus

    assert native._focus_changed(reading(before), reading(after))
    assert not native._focus_changed(reading(after), reading(after))
    assert reading(before).describe() != reading(after).describe()


def test_a_one_line_box_does_not_say_its_text_twice():
    focus = uia.Focus(1, "To", "edit", "ann@example.com", None,
                      caret_line="ann@example.com")
    assert focus.describe() == "edit 'To', showing 'ann@example.com'"


@pytest.mark.parametrize("field, before, after, said", [
    ("toggled", 0, 1, "is now checked"),
    ("selected", False, True, "is now selected"),
    ("name", "Mute", "Unmute", "is now called 'Unmute'"),
    ("selection", None, "Hello", "has 'Hello' selected"),
    ("caret_line", "First", "Second", "has the caret on the line 'Second'"),
])
def test_a_change_is_said_in_words(field, before, after, said):
    old = uia.Focus(1, "Control", "checkbox", "", None)
    new = uia.Focus(1, "Control", "checkbox", "", None)
    setattr(old, field, before)
    setattr(new, field, after)
    assert new.changes_from(old) == [said]


def test_an_item_answers_to_its_list_name():
    # Chromium focuses a list's option, never the list, so a stop on the
    # list's label has to match the item's container.
    item = uia.Focus(1, "Apples", "list item", "", None,
                     container=("list", "Fruit, choose several"))
    assert item.is_called("fruit")
    assert not item.is_called("pears")
    assert item.describe(with_container=True) == (
        "list item 'Apples' in list 'Fruit, choose several'")


def test_a_stop_matches_at_a_word_start_only():
    assert uia.Focus(1, "File", "menu item", "", None).is_called("file")
    assert not uia.Focus(2, "Profile", "tab item", "", None).is_called("file")


def test_the_caret_moving_along_a_line_is_said():
    old = uia.Focus(1, "New name", "edit", "Report", None,
                    caret_line="Report", column=1)
    new = uia.Focus(1, "New name", "edit", "Report", None,
                    caret_line="Report", column=7,
                    place=uia._caret_place("Report", 7, True))
    assert native._focus_changed(old, new)
    assert new.changes_from(old) == ["has the caret at the end of its text"]


@pytest.mark.parametrize("column, said", [
    (1, "at the start of the line"),
    (7, "before 'line'"),
    (6, "after 'First'"),
    (11, "at the end of the line"),
])
def test_the_caret_is_placed_in_words(column, said):
    assert uia._caret_place("First line", column, False) == said


def test_an_empty_document_says_it_is_empty():
    # "At the start of its text" reads as a document with something in it, and
    # sends a drive on to read lines that are not there.
    place = uia._caret_place("", 1, True)
    assert place == "in its text, which is empty"
    empty = uia.Focus(1, "Text editor", "document", "", None, caret_line="",
                      column=1, place=place)
    assert empty.describe() == "document 'Text editor', empty"


def test_a_control_with_no_caret_is_never_called_empty():
    assert uia.Focus(1, "File", "menu item", "", None).describe() \
        == "menu item 'File'"


def test_clearing_a_selection_also_says_where_the_caret_went():
    old = uia.Focus(1, "Name", "edit", "Ann", None, caret_line="Ann",
                    selection="Ann", column=1)
    new = uia.Focus(1, "Name", "edit", "Ann", None, caret_line="Ann",
                    column=4, place="at the end of its text")
    assert new.changes_from(old) == ["has nothing selected",
                                     "has the caret at the end of its text"]


def test_a_selected_item_says_so():
    tab = uia.Focus(1, "Security", "tab item", "", None, selected=True)
    assert tab.describe() == "tab item 'Security', selected"


@pytest.mark.parametrize("before, now, said", [
    ((), ((9,), "Rename"), "pressed enter, and dialog 'Rename' opened, "
                           "with focus on edit 'New name'."),
    (((9,), "Rename"), None, "pressed enter, and dialog 'Rename' closed, and "
                             "focus moved to edit 'New name'."),
    (None, ((9,), "Rename"), "pressed enter, and focus moved to "
                             "edit 'New name'."),
])
def test_a_dialog_opening_or_closing_is_named(monkeypatch, before, now, said):
    monkeypatch.setattr(native.uia, "focused_dialog", lambda: now)
    monkeypatch.setattr(native.uia, "live_regions", lambda _hwnd: [])
    channel = native.NativeChannel()
    assert channel._moved(7, "pressed enter", "edit 'New name'", before) == said


def test_a_status_changed_behind_a_closing_dialog_is_reported(monkeypatch):
    # The page behind a modal is inert, so its status line changing as the
    # dialog closes fires no announcement.
    channel = native.NativeChannel()
    regions = iter([["Nothing has happened yet."],
                    ["Renamed to Report2."]])
    monkeypatch.setattr(native.uia, "live_regions", lambda _hwnd: next(regions))
    monkeypatch.setattr(native.uia, "focused_dialog", lambda: ((9,), "Rename"))
    channel._moved(7, "pressed enter", "edit 'New name'", ())
    monkeypatch.setattr(native.uia, "focused_dialog", lambda: None)
    said = channel._moved(7, "pressed enter", "button 'Open'", ((9,), "Rename"))
    assert said.endswith("The page's status now says 'Renamed to Report2.'.")


def test_a_dialog_a_press_opened_is_reported(press, monkeypatch):
    # activate is how most dialogs are opened, so the reading before it has to
    # carry the dialog or none of this is reachable from a press.
    channel, focus = press
    monkeypatch.setattr(native.uia, "focused_dialog", lambda: ((9,), "Rename"))
    monkeypatch.setattr(native.uia, "live_regions", lambda _hwnd: [])
    focus[:] = [place("Open", dialog=()), place("New name", "edit")]
    result = channel.activate(TARGET, 1)
    assert result.detail == ("activated Move, and dialog 'Rename' opened, "
                             "with focus on edit 'New name'.")


def test_a_dialog_a_press_closed_reports_the_status_it_left(press, monkeypatch):
    channel, focus = press
    regions = iter([["Renamed to Report."]])
    monkeypatch.setattr(native.uia, "live_regions", lambda _hwnd: next(regions))
    monkeypatch.setattr(native.uia, "focused_dialog", lambda: None)
    focus[:] = [place("OK", dialog=((9,), "Rename")), place("Open")]
    result = channel.activate(TARGET, 1)
    assert result.detail == (
        "activated Move, and dialog 'Rename' closed, and focus moved to "
        "button 'Open'. The page's status now says 'Renamed to Report.'.")


def test_a_tick_added_to_a_name_is_not_a_rename():
    # Chromium puts a page's generated tick into the item's name.
    old = uia.Focus(1, "Word wrap", "menu item", "", None, toggled=0)
    new = uia.Focus(1, "✓ Word wrap", "menu item", "", None, toggled=1)
    assert new.changes_from(old) == ["is now checked"]
