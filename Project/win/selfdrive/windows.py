"""How a target's windows relate to one another and to the foreground.

Apart from `channel` so that `capture` can ask too: `channel` imports
`capture`.
"""

import ctypes
from ctypes import wintypes

import win32con
import win32gui
import win32process

from applog import log


_DWMWA_CLOAKED = 14

# A Win32 popup menu: a context menu, a tray icon's menu, a menu bar's
# dropdown.
MENU_CLASS = "#32768"
# GUITHREADINFO.flags while a thread is running a popup menu's loop.
_GUI_POPUPMENUMODE = 0x0010


class GuiThreadInfo(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("hwndActive", wintypes.HWND),
        ("hwndFocus", wintypes.HWND),
        ("hwndCapture", wintypes.HWND),
        ("hwndMenuOwner", wintypes.HWND),
        ("hwndMoveSize", wintypes.HWND),
        ("hwndCaret", wintypes.HWND),
        ("rcCaret", wintypes.RECT),
    ]


def gui_thread_info(thread_id):
    """GetGUIThreadInfo for a thread, 0 for the foreground thread, or None
    when Windows will not say."""
    info = GuiThreadInfo()
    info.cbSize = ctypes.sizeof(GuiThreadInfo)
    if not ctypes.windll.user32.GetGUIThreadInfo(thread_id, ctypes.byref(info)):
        return None
    return info


def on_screen(hwnd):
    """Is the window one the user can see: visible, and not cloaked?

    A CLOSED STORE APP STAYS VISIBLE TO IsWindowVisible. Closing Settings
    suspends it, and its frame stays a visible titled window that the shell
    cloaks off the screen. A window on another virtual desktop is cloaked the
    same way, so it is left out too, as Alt+Tab leaves it out.
    """
    if not win32gui.IsWindowVisible(hwnd):
        return False
    cloaked = wintypes.DWORD()
    try:
        failed = ctypes.windll.dwmapi.DwmGetWindowAttribute(
            wintypes.HWND(hwnd), _DWMWA_CLOAKED,
            ctypes.byref(cloaked), ctypes.sizeof(cloaked))
    except OSError:
        return True
    return bool(failed) or not cloaked.value


def owned_by(window, target):
    """Is `window` owned by the target, directly or through a chain of owned
    windows? A dialog or a popup is owned by the window that opened it, which
    may be the frame or a child inside it."""
    owner = win32gui.GetWindow(window, win32con.GW_OWNER) if window else 0
    while owner:
        if owner == target or win32gui.GetAncestor(owner, win32con.GA_ROOT) == target:
            return True
        owner = win32gui.GetWindow(owner, win32con.GW_OWNER)
    return False


def pids_inside(hwnd):
    """The processes of `hwnd` and of every window inside it: a WebView2 page
    runs in msedgewebview2.exe rather than its host's process. Empty when
    the window has gone."""
    pids = set()

    def collect(child, _extra):
        pids.add(win32process.GetWindowThreadProcessId(child)[1])
        return True

    try:
        pids.add(win32process.GetWindowThreadProcessId(hwnd)[1])
        win32gui.EnumChildWindows(hwnd, collect, None)
    except win32gui.error:
        # Raised when the window has no child windows, or has closed.
        pass
    return pids


def in_front(target):
    """Is the target the window in front, or is one of its own dialogs?

    A DIALOG THE TARGET OPENED COUNTS AS THE TARGET. It is a separate top-level
    window, so comparing the foreground with the target alone refuses every
    action inside Settings, a file picker or a message box, and photographs
    the window without the dialog the user is looking at.
    """
    front = win32gui.GetForegroundWindow()
    return front == target or owned_by(front, target)


def popup_menus(keep=lambda pid: True):
    """The visible popup menus whose process `keep` accepts, the first opened
    first: a submenu comes after the menu it opens from.

    A POPUP MENU IS A TOP-LEVEL WINDOW OF ITS OWN, unowned, so nothing that
    reads the tree of the window it opened over sees it."""
    found = []

    def visit(hwnd, _):
        try:
            if (win32gui.GetClassName(hwnd) == MENU_CLASS
                    and win32gui.IsWindowVisible(hwnd)
                    and keep(win32process.GetWindowThreadProcessId(hwnd)[1])):
                found.append(hwnd)
        except win32gui.error:
            # Closed during the enumeration.
            pass

    try:
        win32gui.EnumWindows(visit, None)
    except win32gui.error as exc:
        # Raised as error 1400 on the silent tests' hidden desktop.
        log(f"popup menus: EnumWindows failed: {exc}")
    # EnumWindows goes from the top of the z-order down.
    found.reverse()
    return found


def menus_of(hwnd):
    """The popup menus the process owning `hwnd` has open, the first opened
    first. [] when the window has gone."""
    # A thread of 0 is the failure: the pid beside it is then whatever the
    # buffer held.
    thread, pid = win32process.GetWindowThreadProcessId(hwnd)
    return popup_menus(lambda owner: owner == pid) if thread else []


def menu_holding_keyboard():
    """The popup menu the foreground thread is running, the innermost when a
    submenu is open, or None.

    THE MENU HAS THE KEYBOARD BUT NOT UIA FOCUS. A context menu opened from
    the keyboard often selects nothing until an arrow is pressed, and until
    then UI Automation reports focus on the control it opened from. A screen
    reader learns of the menu from the menu-start WinEvent instead, and says
    "context menu"."""
    info = gui_thread_info(0)
    if info is None or not info.flags & _GUI_POPUPMENUMODE:
        return None
    owner = info.hwndMenuOwner or info.hwndActive
    if not owner:
        return None
    try:
        thread = win32process.GetWindowThreadProcessId(owner)[0]
        menus = [menu for menu in popup_menus()
                 if win32process.GetWindowThreadProcessId(menu)[0] == thread]
    except win32gui.error:
        return None
    return menus[-1] if menus else None
