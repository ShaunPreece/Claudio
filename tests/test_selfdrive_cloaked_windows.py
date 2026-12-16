"""A cloaked window is not on screen, and is never listed as a target.

A closed Store app such as Settings is suspended, and its frame stays a
visible titled window that the shell cloaks. Listed, it is photographed as a
blank frame, and it stops "nothing else is open" ever being said.
"""

import ctypes
from ctypes import wintypes

import pytest
import win32con
import win32gui

from win.selfdrive.windows import on_screen


_DWMWA_CLOAK = 13


@pytest.fixture
def window():
    """A shown, titled top-level window of this process, not activated."""
    hwnd = win32gui.CreateWindowEx(
        0, "STATIC", "Cloak test", win32con.WS_OVERLAPPEDWINDOW,
        0, 0, 200, 100, 0, 0, 0, None)
    win32gui.ShowWindow(hwnd, win32con.SW_SHOWNOACTIVATE)
    yield hwnd
    win32gui.DestroyWindow(hwnd)


def _cloak(hwnd, on):
    value = wintypes.BOOL(on)
    assert ctypes.windll.dwmapi.DwmSetWindowAttribute(
        wintypes.HWND(hwnd), _DWMWA_CLOAK,
        ctypes.byref(value), ctypes.sizeof(value)) == 0


def test_a_shown_window_is_on_screen(window):
    assert on_screen(window)


def test_a_cloaked_window_is_not_on_screen(window):
    _cloak(window, True)
    assert win32gui.IsWindowVisible(window)
    assert not on_screen(window)
    _cloak(window, False)
    assert on_screen(window)


def test_a_hidden_window_is_not_on_screen(window):
    win32gui.ShowWindow(window, win32con.SW_HIDE)
    assert not on_screen(window)
