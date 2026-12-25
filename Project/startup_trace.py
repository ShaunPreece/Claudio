"""One line per step of a project window opening, in launch.log, timed from the
moment another window asked for it, or from this process starting when
nothing did.

Opening a project spans two processes, and the slow part and a window that
never reaches the front both look the same from outside: a wait with nothing
announced. A gap between two lines is where the time went, and the "front"
lines say whether the keyboard reached the new window or stayed behind.
Several processes write launch.log at once, so each line carries the pid.
"""

import os
import time

from applog import log


# Set by `launcher.launch_new_instance` to the time.time() of the request, and
# read once: Claude's commands and any window this one opens must not
# inherit it.
ASKED_AT_ENV = "CLAUDIO_ASKED_AT"

_started = None
_steps_over = False


def _line(text):
    log(f"{os.getpid()} {text}", name="launch")


def _timed_line(text, at=None):
    _line(f"{(at or time.time()) - _started:6.2f}s  {text}")


def begin(process_began):
    """Start the clock. `process_began` is the time.time() taken before the
    app's imports, so the first line separates starting Python from loading
    the app."""
    global _started, _steps_over
    _steps_over = False
    asked = os.environ.pop(ASKED_AT_ENV, "")
    try:
        _started = float(asked)
        origin = "the request"
    except ValueError:
        _started = process_began
        origin = "Python starting"
    _line(f"--- timed from {origin}")
    if _started != process_began:
        mark("Python running", at=process_began)
    mark("app loaded")


def mark(step, at=None):
    """Note a step, with the seconds since `begin`. Silent once `finished`,
    or if nothing began, so later restarts of the engine write nothing."""
    if _started is None or _steps_over:
        return
    _timed_line(step, at)


def front(own_pid, front_window, when):
    """Whether this process's window holds the front, and what does if not.
    `front_window` is `foreground.front_window()`'s (handle, pid, title).

    Written after `finished` too: Claude is often ready before the later check
    that the window kept the front."""
    if _started is None:
        return
    if front_window is None:
        _timed_line(f"{when}: nothing in front")
    elif front_window[1] == own_pid:
        _timed_line(f"{when}: this window is in front")
    else:
        _timed_line(f"{when}: NOT in front, {front_window[2]!r} "
                    f"(pid {front_window[1]}) is")


def finished(step):
    global _steps_over
    mark(step)
    _steps_over = True
