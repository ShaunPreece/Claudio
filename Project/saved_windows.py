"""The system's own restoring of windows from the last run.

The platform supplies `ignore()`: switch it off for this process, BEFORE the
wx.App exists. Claudio reopens nothing itself, so all the system can add is a
prompt about it.
"""

import sys


if sys.platform == "win32":
    from win.saved_windows import ignore
elif sys.platform == "darwin":
    from mac.saved_windows import ignore
else:
    raise ImportError(f"No saved windows for {sys.platform}: the Windows "
                      "one is win/saved_windows.py")
