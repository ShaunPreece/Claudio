"""Windows' foreground hand-over for new Claudio processes (`launcher`)."""

import ctypes
import os

from applog import log


# A private instance, so this signature reaches no other module's calls.
_user32 = ctypes.WinDLL("user32", use_last_error=True)
_user32.AllowSetForegroundWindow.argtypes = [ctypes.c_uint]


def grant_foreground(pid, done=None):
    """Windows silently refuses SetForegroundWindow from a process with no
    recent user input, which a new one never has: its window opens behind,
    with nothing announced and the keyboard still on the old window.
    AllowSetForegroundWindow hands the right over, and only a foreground
    process may call it, which this one is, the user having just asked for
    the window. Granted to the child's pid, not ASFW_ANY.

    THE RIGHT LAPSES AT THE USER'S NEXT KEY PRESS, so somebody who goes on
    typing while the window loads keeps the keyboard where it is. That is
    left alone: opening a project for later is a reason to go on typing. The
    window left in front says the other is ready (`main._say_open_behind`).
    """
    # A refusal costs only focus, which Alt+Tab fixes, so the window opens
    # regardless.
    if not _user32.AllowSetForegroundWindow(pid):
        log(f"could not grant the foreground to {pid} "
            f"({ctypes.get_last_error()})", name="foreground")
    if done is not None:
        done()


def claim_foreground():
    """SETUP CANNOT HAND THE FOREGROUND OVER: it closes as Claudio starts, long
    before Claudio has a window, and a process started by one that is gone
    is refused the foreground, so the window opens behind, unannounced. Taken
    BEFORE the window exists, by an injected Alt tap that gives this process
    the latest input: then the window activates normally and the screen
    reader follows its focus. Raised by force after it was shown, the focus
    would already be set and nothing would be announced. Up to about 100 ms:
    injected input is processed asynchronously."""
    import time

    from .selfdrive import native

    allow = _user32.AllowSetForegroundWindow
    pid = os.getpid()
    # Only a process that may take the foreground can grant it, itself
    # included, so this asks without changing anything.
    if allow(pid) or not native.masked_alt_tap():
        return
    for _ in range(10):
        time.sleep(0.01)
        if allow(pid):
            return


def accept_foreground(window):
    """Raise asks, and the grant from whoever started this process makes the
    ask work."""
    window.Raise()
