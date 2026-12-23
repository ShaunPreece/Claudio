"""An open popup menu is seen, though it is a window of its own.

A Win32 context menu opened from the keyboard selects nothing until an arrow
is pressed, and until then UI Automation reports focus on the control it
opened from. Focus is read as being on the menu, as a screen reader reports
it, and a look numbers the menu's items after the window's own controls.
"""

import pytest

from helpers import FakeAutomation, UiaElement, UiaTree, control_list
from selfdrive.channel import Target
from win.selfdrive import desktop as desktop_channel
from win.selfdrive import uia, windows


MENU, OTHER = "#32768", "Button"
BUTTON, LIST_ITEM, MENU_ITEM = 50000, 50007, 50011


# ---- finding the menus ---------------------------------------------------

@pytest.fixture
def desktop(monkeypatch):
    """Top-level windows from the top of the z-order down, as
    (handle, class, visible, pid)."""
    shown = []

    def by_handle(hwnd):
        return next(w for w in shown if w[0] == hwnd)

    monkeypatch.setattr(windows.win32gui, "EnumWindows",
                        lambda visit, extra: [visit(w[0], extra) for w in shown])
    monkeypatch.setattr(windows.win32gui, "GetClassName",
                        lambda hwnd: by_handle(hwnd)[1])
    monkeypatch.setattr(windows.win32gui, "IsWindowVisible",
                        lambda hwnd: by_handle(hwnd)[2])
    monkeypatch.setattr(windows.win32process, "GetWindowThreadProcessId",
                        lambda hwnd: (hwnd * 10, by_handle(hwnd)[3]))
    return shown


def test_only_visible_menus_of_the_process_are_found(desktop):
    desktop[:] = [(1, MENU, True, 5), (2, MENU, False, 5), (3, OTHER, True, 5),
                  (4, MENU, True, 6)]
    assert windows.popup_menus(lambda pid: pid == 5) == [1]


def test_a_submenu_comes_after_the_menu_it_opens_from(desktop):
    # The submenu is on top, so EnumWindows meets it first.
    desktop[:] = [(9, MENU, True, 5), (8, MENU, True, 5)]
    assert windows.popup_menus() == [8, 9]


def test_a_window_that_has_gone_has_no_menus(monkeypatch, desktop):
    desktop[:] = [(1, MENU, True, 5)]
    # The thread is 0 when the window is gone, and the pid is garbage.
    monkeypatch.setattr(windows.win32process, "GetWindowThreadProcessId",
                        lambda hwnd: (0, 5))
    assert windows.menus_of(77) == []


class Info:
    def __init__(self, flags, owner=1):
        self.flags = flags
        self.hwndMenuOwner = owner
        self.hwndActive = owner


def test_the_innermost_menu_of_the_foreground_thread_holds_the_keyboard(
        monkeypatch, desktop):
    desktop[:] = [(1, OTHER, True, 5), (3, MENU, True, 5), (2, MENU, True, 5)]
    monkeypatch.setattr(windows, "gui_thread_info", lambda _thread: Info(0x10))
    # Menus 2 and 3 share the owner's thread.
    monkeypatch.setattr(windows.win32process, "GetWindowThreadProcessId",
                        lambda hwnd: (10 if hwnd in (1, 2, 3) else 99, 5))
    assert windows.menu_holding_keyboard() == 3


def test_no_menu_holds_the_keyboard_outside_a_menu_loop(monkeypatch, desktop):
    desktop[:] = [(2, MENU, True, 5)]
    monkeypatch.setattr(windows, "gui_thread_info", lambda _thread: Info(0))
    assert windows.menu_holding_keyboard() is None


# ---- focus ------------------------------------------------------------------

def test_focus_on_a_menu_item_is_left_alone(monkeypatch):
    monkeypatch.setattr(windows, "menu_holding_keyboard", lambda: 3)
    item = UiaElement(MENU_ITEM, "Edit")
    assert uia._menu_or(item) is item
    assert not item.released


def test_focus_is_on_the_menu_while_nothing_in_it_is_selected(monkeypatch):
    menu = UiaElement(50009, "Context")
    monkeypatch.setattr(windows, "menu_holding_keyboard", lambda: 3)
    monkeypatch.setattr(uia, "automation", lambda: FakeAutomation({3: menu}))
    opened_from = UiaElement(LIST_ITEM, "Announcements on or off")
    assert uia._menu_or(opened_from) is menu
    assert opened_from.released


def test_focus_is_where_uia_says_with_no_menu_open(monkeypatch):
    monkeypatch.setattr(windows, "menu_holding_keyboard", lambda: None)
    focused = UiaElement(LIST_ITEM, "Announcements on or off")
    assert uia._menu_or(focused) is focused


# ---- numbering --------------------------------------------------------------

def item(control, name, identity):
    """An element with a size, so it is numbered, and a runtime id given."""
    return UiaElement(control, name, (0, 0, 10, 10), identity)


def test_a_menus_items_are_numbered_after_the_window(monkeypatch):
    window = UiaTree([item(BUTTON, "Add a shortcut", (1,)),
                      item(LIST_ITEM, "Announcements on or off", (2,))])
    menu = UiaTree([item(MENU_ITEM, "Edit", (3,)),
                    item(MENU_ITEM, "Turn off", (4,))])
    monkeypatch.setattr(uia, "automation",
                        lambda: FakeAutomation({7: window, 30: menu}))
    monkeypatch.setattr(windows, "menus_of", lambda hwnd: [30])
    assert [(control, name) for _e, control, name, _i in uia._actionable(7)] == [
        (BUTTON, "Add a shortcut"), (LIST_ITEM, "Announcements on or off"),
        (MENU_ITEM, "Edit"), (MENU_ITEM, "Turn off")]


# ---- the look -----------------------------------------------------------

@pytest.fixture
def channel(monkeypatch):
    made = desktop_channel.RehearsalChannel()
    monkeypatch.setattr(made, "_hwnd", lambda _target: 7)
    monkeypatch.setattr(desktop_channel.win32gui, "GetWindowText", lambda _h: "AccessCaster")
    return made


def look(channel, monkeypatch, found):
    monkeypatch.setattr(desktop_channel.uia, "read_window",
                        lambda _hwnd, *_narrowing: control_list(*found))
    return channel.describe(Target(7, "AccessCaster")).text


def test_a_look_says_which_numbers_are_in_the_open_menu(channel, monkeypatch):
    text = look(channel, monkeypatch, [
        uia.Found(1, "Announcements on or off", LIST_ITEM, True),
        uia.Found(2, "Edit", MENU_ITEM, True, popup=True),
        uia.Found(3, "Delete", MENU_ITEM, True, popup=True)])
    assert "A menu is open over the window: numbers 2 to 3 are in it." in text
    assert "press Escape to close it" in text


def test_a_long_window_leaves_room_for_its_open_menu(monkeypatch):
    window = UiaTree([item(BUTTON, f"Row {n}", (1, n)) for n in range(5)])
    menu = UiaTree([item(MENU_ITEM, "Edit", (3,))])
    monkeypatch.setattr(uia, "automation",
                        lambda: FakeAutomation({7: window, 30: menu}))
    monkeypatch.setattr(windows, "menus_of", lambda hwnd: [30])
    monkeypatch.setattr(uia, "popup_ids", lambda _hwnd: {(3,)})
    monkeypatch.setattr(uia, "_client_frame", lambda _hwnd: ((0, 0), (99, 99)))
    found = uia.boxes(7, limit=2)
    assert [(it.index, it.name) for it in found] == [
        (1, "Row 0"), (2, "Row 1"), (6, "Edit")]
    assert found.cut and found.menu == [6]


def test_a_look_with_no_menu_open_says_nothing_of_one(channel, monkeypatch):
    text = look(channel, monkeypatch, [
        uia.Found(1, "Announcements on or off", LIST_ITEM, True)])
    assert "menu" not in text
