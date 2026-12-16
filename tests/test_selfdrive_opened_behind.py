"""A window that opens BEHIND the one in front is reported as such.

Windows denies the foreground to a process the user has not just interacted
with, so a browser asked for a link while another app is in front opens its
window behind that app. The handle is good, but everything that works on "the
window in front" then works on the wrong window, so a result that says only
"opened" sends the next step at the wrong target.
"""

import pytest

from win.selfdrive import apps


BEFORE = {1: "Notepad"}
NEW = 2
FRONT_TITLES = {1: "Notepad", 2: "BBC - Home"}


@pytest.fixture
def windows(monkeypatch):
    """The window list and the foreground, both answerable per test."""
    state = {"titles": dict(BEFORE), "front": 1}
    monkeypatch.setattr(apps, "window_titles", lambda: state["titles"])

    import win32gui
    monkeypatch.setattr(win32gui, "GetForegroundWindow",
                        lambda: state["front"])
    monkeypatch.setattr(win32gui, "IsWindowVisible", lambda hwnd: True)
    monkeypatch.setattr(win32gui, "GetWindowText",
                        lambda hwnd: FRONT_TITLES.get(hwnd, ""))
    return state


def test_a_new_window_that_took_the_front_is_in_front(windows):
    windows["titles"] = {1: "Notepad", NEW: "BBC - Home"}
    windows["front"] = NEW
    shown = apps.wait_for_shown_window(BEFORE, was_front=1, timeout=1.0,
                                       poll=0.01)
    assert shown == (NEW, True)


def test_a_new_window_denied_the_front_is_reported_behind(windows):
    # The foreground never leaves Notepad, which is what Windows does when it
    # refuses the change. The window is still found, by the new-handle branch.
    windows["titles"] = {1: "Notepad", NEW: "BBC - Home"}
    windows["front"] = 1
    shown = apps.wait_for_shown_window(BEFORE, was_front=1, timeout=1.0,
                                       poll=0.01)
    assert shown == (NEW, False)


def test_a_retitled_window_that_stayed_put_is_behind(windows):
    # A running browser opens a link as a TAB in a window that is not in
    # front: no new handle, only a new title.
    windows["titles"] = {1: "Notepad", 3: "BBC - Home"}
    shown = apps.wait_for_shown_window({1: "Notepad", 3: "Blank"},
                                       was_front=1, timeout=1.0, poll=0.01)
    assert shown == (3, False)


def test_a_new_window_beats_a_retitled_one_earlier_in_the_list(windows):
    # A player that changes track while a link opens is retitled, and comes
    # before the browser's new window in the z-order.
    windows["titles"] = {1: "Notepad", 3: "Next track", NEW: "BBC - Home"}
    shown = apps.wait_for_shown_window({1: "Notepad", 3: "This track"},
                                       was_front=1, timeout=1.0, poll=0.01)
    assert shown == (NEW, False)


def test_nothing_shown_is_still_none(windows):
    assert apps.wait_for_shown_window(BEFORE, was_front=1, timeout=0.05,
                                      poll=0.01) is None


def test_the_report_names_the_window_that_kept_the_front(monkeypatch):
    from win.selfdrive import native

    monkeypatch.setattr(native.win32gui, "GetForegroundWindow", lambda: 1)
    monkeypatch.setattr(native.win32gui, "GetWindowText",
                        lambda hwnd: FRONT_TITLES.get(hwnd, ""))
    said = native._behind(NEW)
    assert "Notepad is still in front" in said
    assert "list_targets" in said


def test_an_unnamed_front_still_says_it_did_not_come_forward(monkeypatch):
    from win.selfdrive import native

    monkeypatch.setattr(native.win32gui, "GetForegroundWindow", lambda: 0)
    monkeypatch.setattr(native.win32gui, "GetWindowText", lambda hwnd: "")
    assert "it did not come forward" in native._behind(NEW)
