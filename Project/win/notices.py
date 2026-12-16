"""Windows' listen lock notice (`ui.notices`). wx.RichMessageDialog is
Windows' own task dialog, with no wx window to compare or end, so it is found
among the thread's windows."""

import ctypes
import os

import win32api
import win32con
import win32gui

from applog import log


# A task dialog's message for pressing one of its buttons.
_TDM_CLICK_BUTTON = win32con.WM_USER + 102


def log_front(title):
    """The foreground's process and class, there being no wx window to
    compare: a notice denied the foreground is read by no screen reader."""
    user32 = ctypes.windll.user32
    front = user32.GetForegroundWindow()
    if not front:
        log(f"notice '{title}' up; no window is in the foreground",
            name="voice")
        return
    pid = ctypes.c_ulong()
    user32.GetWindowThreadProcessId(front, ctypes.byref(pid))
    name = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(front, name, len(name))
    where = "this process" if pid.value == os.getpid() else "another process"
    log(f"notice '{title}' up; the foreground is {name.value} "
        f"in {where}", name="voice")


def cancel(title):
    def visit(hwnd, _):
        if (win32gui.GetClassName(hwnd) == "#32770"
                and win32gui.GetWindowText(hwnd) == title):
            win32gui.PostMessage(hwnd, _TDM_CLICK_BUTTON, win32con.IDCANCEL, 0)
        return True

    try:
        win32gui.EnumThreadWindows(win32api.GetCurrentThreadId(), visit, None)
    except win32gui.error as exc:
        log(f"notice '{title}' could not be cancelled: {exc}", name="voice")
