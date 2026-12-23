"""A target that loses the front, with the drive not paused, is brought back by
the run itself (`Run._bring_target_back`): the user did not move it, as their
own key or click would have paused the drive first."""

import os

import pytest
import win32con
import win32gui

from helpers import bare_run
from win.selfdrive import native


pytestmark = pytest.mark.desktop


class _NotPaused:
    def paused(self):
        return False


def test_a_target_another_window_took_the_front_from_is_brought_back(
        open_window):
    target = open_window("activate")
    other = open_window("typing")
    other.focus()
    assert not native.in_front(target.hwnd)
    run = bare_run(target.channel, gate=_NotPaused(), target=target.target)
    assert run._target_moved_away() is None
    assert native.in_front(target.hwnd)
    [said] = run._narrator.said
    assert said.startswith(f"Back to {target.prefix}")


def test_an_app_the_drive_starts_comes_to_the_front(open_window):
    """Started by the shell rather than the window in front, an app can open
    behind it. Character Map: on every Windows, one plain window, nothing to
    save on closing."""
    in_front = open_window("activate")
    in_front.focus()
    path = os.path.join(os.environ["SystemRoot"], "System32", "charmap.exe")
    result = in_front.channel.launch(path)
    hwnd = in_front.channel._hwnd(result.opened)
    try:
        assert native.in_front(hwnd)
    finally:
        win32gui.PostMessage(hwnd, win32con.WM_CLOSE, 0, 0)
