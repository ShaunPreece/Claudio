"""Spawn another copy of the app in its own window, pointed at a chosen folder.
Each window is an independent process with its own Claude and conversation,
titled by its folder and reached with Alt+Tab.

Do not merge the windows into one process. A wx dialog is application modal
on Windows (ShowWindowModal falls back to ShowModal outside macOS), so windows
sharing a process would all freeze behind one window's approval dialog.
"""

import os
import subprocess
import sys
import time

import startup_trace
from child_processes import DETACHED


# The platform supplies:
#   - `grant_foreground(pid, done=None)`: let the process just started bring
#     its own window to the front, then `done()` on the UI thread. This
#     process must still be running, and in front, until then. Never raises.
#   - `claim_foreground()`: make this process able to bring its first window
#     to the front, for a launch from Setup's Finished page. Never raises.
#   - `accept_foreground(window)`: on the UI thread, once this process's
#     first window is shown, take the front it was granted.
if sys.platform == "win32":
    from win.launcher import accept_foreground, claim_foreground, grant_foreground
elif sys.platform == "darwin":
    from mac.launcher import accept_foreground, claim_foreground, grant_foreground
else:
    raise ImportError(f"No foreground hand-over for {sys.platform}: the "
                      "Windows one is win/launcher.py")


# Set for a window that should switch Remote Control on as soon as its session
# is ready: one opened from the phone, so the phone can reach it.
REMOTE_CONTROL_ENV = "CLAUDIO_REMOTE_CONTROL"


# The window a new one was opened from, as "pid:handle". Read once
# (`take_opener`): Claude's commands must not inherit it.
OPENER_ENV = "CLAUDIO_OPENED_FROM"


# Passed by Setup's "Launch Claudio" on its Finished page (installer.iss).
FROM_SETUP_ARG = "--from-setup"


def app_command():
    """The command that starts another copy of Claudio, as a list. A frozen
    (PyInstaller) build has no main.py or pythonw.exe on disk, so it is its
    own executable; a source run is pythonw on main.py, so no console window
    opens."""
    if getattr(sys, "frozen", False):
        return [sys.executable]
    pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "main.py")
    return [pythonw if os.path.exists(pythonw) else sys.executable, script]


def take_opener():
    """(pid, handle) of the window that opened this process, or None."""
    pid, _, handle = os.environ.pop(OPENER_ENV, "").partition(":")
    try:
        return int(pid), int(handle)
    except ValueError:
        return None


def launch_new_instance(folder, remote_control=False, handed_over=None,
                        opener=None):
    """Start a new app window for the given folder. Detached, so it keeps
    running independently of the window that launched it. `handed_over()`
    once it may take the front (`grant_foreground`). `opener`: the handle
    (`foreground.own_handle`) of the window it was asked for from, which
    says so if the new one opens behind it (`main._say_open_behind`)."""
    env = dict(os.environ)
    env["CLAUDE_START_DIR"] = folder
    # Popped otherwise, or every window opened from a phone-opened window would
    # inherit it and register with the phone too.
    if remote_control:
        env[REMOTE_CONTROL_ENV] = "1"
    else:
        env.pop(REMOTE_CONTROL_ENV, None)
    if opener is None:
        env.pop(OPENER_ENV, None)
    else:
        env[OPENER_ENV] = f"{os.getpid()}:{opener}"
    env[startup_trace.ASKED_AT_ENV] = repr(time.time())

    # The new copy reads its folder from CLAUDE_START_DIR.
    cmd = app_command()
    # Its unhandled errors go to crash.log (`crash_log`), so its own output
    # is not kept.
    proc = subprocess.Popen(
        cmd,
        env=env,
        cwd=os.path.dirname(cmd[-1]),
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        close_fds=True,
        **DETACHED,
    )
    grant_foreground(proc.pid, handed_over)
