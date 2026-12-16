"""Drawing at the display's real resolution.

The platform supplies `declare()`: make this process draw at the display's
own scale, once, BEFORE any window exists. Returns a word for the log.
"""

import sys


if sys.platform == "win32":
    from win.display_scaling import declare
elif sys.platform == "darwin":
    from mac.display_scaling import declare
else:
    raise ImportError(f"No display scaling for {sys.platform}: the Windows "
                      "one is win/display_scaling.py")
