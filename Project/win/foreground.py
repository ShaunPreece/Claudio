"""Windows' foreground (`foreground`): top-level windows, brought forward past
the foreground lock by Self Drive's own focus routine."""

import ctypes
import os

import win32con
import win32gui
import win32process

from selfdrive import channel as channels

from .selfdrive import apps, native, uia


SHELL_PROCESSES = frozenset({
    "explorer.exe", "shellexperiencehost.exe", "startmenuexperiencehost.exe",
    "searchhost.exe", "searchapp.exe", "lockapp.exe"})


def front_window():
    front = win32gui.GetForegroundWindow()
    root = win32gui.GetAncestor(front, win32con.GA_ROOT) if front else 0
    if not root:
        return None
    _, pid = win32process.GetWindowThreadProcessId(root)
    return root, pid, win32gui.GetWindowText(root)


def window_exists(handle):
    return bool(handle) and bool(win32gui.IsWindow(handle))


def nearest_front(handles):
    """EnumWindows lists top-level windows in z-order, the front first.
    Every one is visited: a callback returning False makes some pywin32
    versions raise."""
    wanted, found = set(handles), []

    def visit(hwnd, _extra):
        if hwnd in wanted and not found:
            found.append(hwnd)
        return True

    if wanted:
        win32gui.EnumWindows(visit, None)
    return found[0] if found else None


def window_title(handle):
    return win32gui.GetWindowText(handle)


def process_name(pid):
    return apps.process_name(pid)


def default_browser():
    return os.path.basename(apps.default_browser_path()).lower()


def bring_forward(handle):
    return native.NativeChannel().focus(
        channels.Target(handle, win32gui.GetWindowText(handle))).landed


def raise_window(handle):
    """RAISING A BROWSER DOES NOT PUT FOCUS IN ITS PAGE (`uia.focus_document`),
    so the page is focused once the window is in front."""
    if not bring_forward(handle):
        return False, None
    found = uia.focus_document(handle)
    where = uia.focus_in()
    return True, (f"page found={found}, focus on "
                  f"{where.describe() if where else 'unknown'}")


def bring_own_forward(window):
    return bring_forward(window.GetHandle())


def activate(window):
    """SetForegroundWindow, not Raise: Raise alone hands a window the keyboard
    without Windows announcing a new foreground window, so a screen reader
    says nothing and the window seems not to have come. It works only with
    the right to the foreground, which the process that asked for the window
    grants (`launcher.grant_foreground`), so Raise is the fallback."""
    if not ctypes.windll.user32.SetForegroundWindow(window.GetHandle()):
        window.Raise()


def make_way():
    """Nothing floats: Windows asks for no permission through a prompt of
    its own (`win.permissions`)."""
    return set()


def bring_new_forward(before):
    return False


def own_handle(window):
    return window.GetHandle()


def set_listed(listed):
    """Nothing to do: a process is in Alt+Tab only through its windows."""
