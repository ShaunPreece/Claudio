"""The shared list box and dropdown raise their change events for a selection
made through an accessibility API, which reaches the control as a selection
message sent from another thread (what UIA's proxy sends for
SelectionItem.Select). The drop-down list's open and close are pretended:
a hidden dropdown cannot open."""

import ast
import ctypes
import sys
import threading
import time
from ctypes import wintypes

import pytest


if sys.platform != "win32":
    pytest.skip("Windows' list messages", allow_module_level=True)

wx = pytest.importorskip("wx")

from helpers import project_sources  # noqa: E402
from win import lists  # noqa: E402
from win.lists import Choice, ListBox  # noqa: E402


LB_SETCURSEL = 0x0186
CB_SETCURSEL = 0x014E
WM_COMMAND = 0x0111
CBN_CLOSEUP, CBN_SELENDOK, CBN_SELENDCANCEL = 8, 9, 10
_user32 = ctypes.WinDLL("user32")
_user32.SendMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM,
                                 wintypes.LPARAM)
_user32.SendMessageW.restype = ctypes.c_ssize_t


def _heard(control, event):
    control.heard = []
    control.Bind(event, lambda e: control.heard.append(
        (e.GetSelection(), e.GetString(), control.GetSelection())))


@pytest.fixture
def frame(app):
    made = wx.Frame(None)
    yield made
    made.Destroy()


@pytest.fixture
def listbox(frame):
    box = ListBox(frame, choices=["alpha", "beta", "gamma"])
    box.SetSelection(0)
    _heard(box, wx.EVT_LISTBOX)
    return box


@pytest.fixture
def choice(frame):
    made = Choice(wx.Panel(frame), choices=["red", "green", "blue"])
    made.SetSelection(0)
    _heard(made, wx.EVT_CHOICE)
    return made


def _send_from_another_thread(app, hwnd, msg, wparam):
    """SendMessage from a worker. The GUI thread takes a cross-thread sent
    message only while it is reading its queue, so it yields until the send
    returns."""
    thread = threading.Thread(target=_user32.SendMessageW,
                              args=(hwnd, msg, wparam, 0))
    thread.start()
    deadline = time.monotonic() + 5
    while thread.is_alive() and time.monotonic() < deadline:
        wx.YieldIfNeeded()
        time.sleep(0.01)
    assert not thread.is_alive()
    app.ProcessPendingEvents()


def _drop_list(choice):
    info = lists._COMBOBOXINFO(cbSize=ctypes.sizeof(lists._COMBOBOXINFO))
    assert lists._user32.GetComboBoxInfo(choice.GetHandle(), ctypes.byref(info))
    return info.hwndList


def _notify(app, choice, *codes):
    """The combo's notifications to its parent as the list closes."""
    parent = choice.GetParent().GetHandle()
    for code in codes:
        _user32.SendMessageW(parent, WM_COMMAND,
                             (code << 16) | (choice.GetId() & 0xFFFF),
                             choice.GetHandle())
    app.ProcessPendingEvents()


def test_a_list_selection_from_another_thread_raises_the_event(app, listbox):
    _send_from_another_thread(app, listbox.GetHandle(), LB_SETCURSEL, 2)
    assert listbox.GetSelection() == 2
    assert listbox.heard == [(2, "gamma", 2)]


def test_a_repeated_send_raises_it_once(app, listbox):
    """UIA's proxy sends the same LB_SETCURSEL twice for one Select."""
    _send_from_another_thread(app, listbox.GetHandle(), LB_SETCURSEL, 1)
    _send_from_another_thread(app, listbox.GetHandle(), LB_SETCURSEL, 1)
    assert listbox.heard == [(1, "beta", 1)]


def test_the_apps_own_set_selection_raises_nothing(app, listbox, choice):
    listbox.SetSelection(2)
    choice.SetSelection(2)
    app.ProcessPendingEvents()
    assert listbox.heard == choice.heard == []


def test_a_closed_dropdown_raises_the_event_at_once(app, choice):
    _send_from_another_thread(app, choice.GetHandle(), CB_SETCURSEL, 2)
    assert choice.heard == [(2, "blue", 2)]


def test_an_open_dropdown_waits_for_the_close(app, choice, monkeypatch):
    """What UIA does: choose in the open list, then close it, which Windows
    reports as a cancel although the new item stays chosen."""
    monkeypatch.setattr(lists, "_dropped", lambda _hwnd: True)
    _send_from_another_thread(app, _drop_list(choice), LB_SETCURSEL, 2)
    assert choice.heard == []
    _notify(app, choice, CBN_SELENDCANCEL, CBN_CLOSEUP)
    assert choice.heard == [(2, "blue", 2)]


def test_an_accepted_close_is_heard_once(app, choice, monkeypatch):
    """Enter or a click accepts the item, and wx announces that itself."""
    monkeypatch.setattr(lists, "_dropped", lambda _hwnd: True)
    _send_from_another_thread(app, _drop_list(choice), LB_SETCURSEL, 1)
    _notify(app, choice, CBN_SELENDOK, CBN_CLOSEUP)
    assert [heard[0] for heard in choice.heard] == [1]


def test_a_destroyed_dropdown_leaves_its_parent_unwatched(app, frame):
    panel = wx.Panel(frame)
    made = Choice(panel, choices=["one"])
    combo = made.GetHandle()
    made.Destroy()
    hooks = lists._watcher()._hooks
    assert all(owner != combo for entries in hooks.values()
               for owner, _hook, _watch in entries)


def test_every_list_and_dropdown_is_the_shared_one():
    """A plain wx.ListBox or wx.Choice would leave its dialog on the old item
    whenever an accessibility API chooses one."""
    plain = []
    for source in project_sources():
        for node in ast.walk(source.tree):
            if (isinstance(node, ast.Call)
                    and ast.unparse(node.func) in ("wx.ListBox", "wx.Choice")):
                plain.append(f"{source.path.name}:{node.lineno}")
    assert plain == []
