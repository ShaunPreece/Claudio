"""Windows' half of `selfupdate.restart`."""

import ctypes
import ctypes.wintypes

from selfupdate.checker import log


# ShowWindow's SW_RESTORE: an iconised window cannot take the foreground.
_SW_RESTORE = 9


def surface(hwnd):
    """Bring `hwnd` to the front on a launch that FOLLOWED OUR OWN INSTALLER,
    and on no other.

    Setup reopens the window, but by then the foreground has moved
    on and Windows will not hand it to a process that did not ask for it, so
    Claudio comes back behind whatever the user turned to. A screen reader
    drops events from a background window, so "Claudio has updated" is not
    heard either, and the user is left with no sign that anything happened.
    They did not choose to leave Claudio; Claudio removed itself from under
    them, and this puts them back.

    Attaching to the input queue of the thread that holds the foreground is
    what lifts the restriction. NOT a synthetic Alt tap, which is the other
    way round it: that keystroke goes to whatever app the user is working in,
    where a lone Alt opens the menu bar.

    True if the window ended up in front. Best effort by nature, so the
    caller carries on either way."""
    try:
        user32 = ctypes.windll.user32
        hwnd = ctypes.wintypes.HWND(hwnd)
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, _SW_RESTORE)
        front = user32.GetForegroundWindow()
        theirs = user32.GetWindowThreadProcessId(front, None) if front else 0
        ours = ctypes.windll.kernel32.GetCurrentThreadId()
        attached = bool(theirs) and theirs != ours and bool(
            user32.AttachThreadInput(ours, theirs, True))
        try:
            user32.BringWindowToTop(hwnd)
            landed = bool(user32.SetForegroundWindow(hwnd))
        finally:
            if attached:
                user32.AttachThreadInput(ours, theirs, False)
    except (AttributeError, OSError, ValueError) as exc:
        log(f"could not surface the window: {type(exc).__name__}: {exc}")
        return False
    log(f"surfaced the window after the update: landed={landed}")
    return landed
