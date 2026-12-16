"""Asking the system to open this window again after the installer has closed
it, and the arguments a restarted window is opened with.

CLAUDIO DOES NOT EXIT ITSELF TO INSTALL. The installer has Windows Restart
Manager ask every Claudio window to close, and /RESTARTAPPLICATIONS brings
back the ones that registered here.
Exiting first would leave Restart Manager nothing to restart, so Claudio would
install and never reopen.

REGISTERED ONLY WHEN AN INSTALL IS ABOUT TO START, never at launch. The same
registration also offers to relaunch after a crash, a hang or a reboot, and
Claudio wants none of those: the flags below switch all three off, and
registering late means a Claudio that has never started an installer is not
registered at all.

ONLY THE WINDOW THAT STARTED THE INSTALL COMES BACK. Every Claudio window is
its own process, and the other processes have not registered, so Restart
Manager closes them and leaves them closed. The decision dialog says so in
words rather than leaving the user to discover it.
"""

import sys


# The platform supplies:
#   - `register(arguments)`: be started again with `arguments` (a list) once
#     an installer has closed this process. True if the system accepted it.
#   - `unregister()`: drop that, when the installer could not be started.
#     Never raises.
#   - `surface(hwnd)`: on a launch that followed our own installer, bring the
#     window to the front. True if it got there; never raises.
if sys.platform == "win32":
    from win.restart import register, surface, unregister
elif sys.platform == "darwin":
    from mac.restart import register, surface, unregister
else:
    raise ImportError(f"No restart after an update for {sys.platform}: the "
                      "Windows one is win/restart.py")

# The folder a restarted window reopens on, and the conversation it reopens in
# that folder when it had one. Windows prepends the executable itself, so only
# the arguments are registered.
FOLDER_ARG = "--folder"
RESUME_ARG = "--resume"


def folder_argument(argv):
    """The folder named by FOLDER_ARG in `argv`, or None. Only a restart
    passes this: an ordinary launch uses CLAUDE_START_DIR."""
    return _value_after(argv, FOLDER_ARG)


def resume_argument(argv):
    """The conversation id named by RESUME_ARG in `argv`, or None. Only a
    restart passes this."""
    return _value_after(argv, RESUME_ARG)


def _value_after(argv, flag):
    try:
        index = argv.index(flag)
    except ValueError:
        return None
    return argv[index + 1] if index + 1 < len(argv) else None
