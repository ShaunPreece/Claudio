"""Keeping the computer from sleeping while a feature the user turned on
needs it. Only the system is held awake; the screen still turns off.

The platform supplies:
  - `hold(reason)`: hold the system awake, naming `reason` where the system
    lists what is holding it. Returns a handle, or None after logging a
    failure.
  - `release(handle)`: end that hold.
"""

import sys
import threading


if sys.platform == "win32":
    from win.stay_awake import hold, release
elif sys.platform == "darwin":
    from mac.stay_awake import hold, release
else:
    raise ImportError(f"No way to stay awake on {sys.platform}: the Windows "
                      "one is win/stay_awake.py")


class StayAwake:
    """Holds the computer awake from `hold` to `release`. Both are safe to
    call more than once and from any thread. A failure is logged, never
    raised: staying awake is a convenience, and the feature works without
    it."""

    def __init__(self, reason):
        self._reason = reason
        self._handle = None
        self._lock = threading.Lock()

    def hold(self):
        with self._lock:
            if self._handle is None:
                self._handle = hold(self._reason)

    def release(self):
        with self._lock:
            handle, self._handle = self._handle, None
            if handle is not None:
                release(handle)
