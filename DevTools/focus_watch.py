"""A pytest plugin naming every test during which one of its windows was
activated.

Loaded by `run_silent_tests.py --watch-focus`. The suite runs on a desktop
nobody is looking at, where Windows reports no foreground changes, so this
watches activation from inside instead: a CBT hook on the test thread sees
every window the thread activates (HCBT_ACTIVATE) and every focus change
(HCBT_SETFOCUS), on any desktop. On the user's own desktop each of those would
have taken the keyboard from whatever they were typing in.

Windows other threads create are not seen, nor a console window a child
process opens.
"""

import ctypes
from ctypes import wintypes

import pywintypes
import win32gui


_WH_CBT = 5
_HCBT_ACTIVATE = 5
_HCBT_SETFOCUS = 9

_user32 = ctypes.windll.user32
_kernel32 = ctypes.windll.kernel32
_PROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, wintypes.WPARAM,
                           wintypes.LPARAM)
_user32.CallNextHookEx.argtypes = (wintypes.HHOOK, ctypes.c_int,
                                   wintypes.WPARAM, wintypes.LPARAM)
_user32.CallNextHookEx.restype = ctypes.c_ssize_t
_user32.SetWindowsHookExW.argtypes = (ctypes.c_int, _PROC, wintypes.HINSTANCE,
                                      wintypes.DWORD)
_user32.SetWindowsHookExW.restype = wintypes.HHOOK

_current = {"test": "(before any test)"}
_seen = []


def _describe(hwnd):
    try:
        root = win32gui.GetAncestor(hwnd, 2) or hwnd  # GA_ROOT
        return f"{win32gui.GetClassName(root)} {win32gui.GetWindowText(root)!r}"
    except pywintypes.error:
        # The window can be destroyed between the hook firing and this read.
        return f"window {hwnd}"


@_PROC
def _on_cbt(code, wparam, lparam):
    if code in (_HCBT_ACTIVATE, _HCBT_SETFOCUS) and wparam:
        what = "activated" if code == _HCBT_ACTIVATE else "focused"
        entry = (_current["test"], what, _describe(wparam))
        if entry not in _seen:
            _seen.append(entry)
    return _user32.CallNextHookEx(None, code, wparam, lparam)


_hook = _user32.SetWindowsHookExW(_WH_CBT, _on_cbt, None,
                                  _kernel32.GetCurrentThreadId())


def pytest_runtest_setup(item):
    _current["test"] = item.nodeid


def pytest_terminal_summary(terminalreporter):
    reporter = terminalreporter
    reporter.section("windows activated or focused")
    if not _hook:
        reporter.write_line("The hook could not be set.")
    elif not _seen:
        reporter.write_line("None.")
    for test, what, window in _seen:
        reporter.write_line(f"{test}: {what} {window}")
