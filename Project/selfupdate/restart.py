"""The window an update brings back: the arguments it is opened with, and
putting it in front.

CLAUDIO DOES NOT EXIT ITSELF TO INSTALL. The installer closes every Claudio,
and opens the one that asked for the update again with the arguments it was
given (`installer.start`).

ONLY THE WINDOW THAT STARTED THE INSTALL COMES BACK. Every Claudio window is
its own process, and the installer closes the others and leaves them closed.
The decision dialog says so in words rather than leaving the user to discover
it.
"""

import sys


# The platform supplies:
#   - `surface(hwnd)`: on a launch that followed our own installer, bring the
#     window to the front. True if it got there; never raises.
if sys.platform == "win32":
    from win.restart import surface
elif sys.platform == "darwin":
    from mac.restart import surface
else:
    raise ImportError(f"No restart after an update for {sys.platform}: the "
                      "Windows one is win/restart.py")

# The folder a restarted window reopens on, and the conversation it reopens in
# that folder when it had one.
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
