"""A quit asked of Claudio by the system rather than the user, such as macOS's
Quit and Reopen once Screen Recording is turned on, or a log out.

The platform supplies:
  - `watch(on_quit)`: on the UI thread, call `on_quit()` for such a quit in
    place of the usual handling, which asks before leaving setup. `on_quit`
    ends the process itself.
  - `stop()`: the usual handling again.
"""

import sys


if sys.platform == "win32":
    from win.system_quit import stop, watch
elif sys.platform == "darwin":
    from mac.system_quit import stop, watch
else:
    raise ImportError(f"No system quit for {sys.platform}: the Windows one is "
                      "win/system_quit.py")
