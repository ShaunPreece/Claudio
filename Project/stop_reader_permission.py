"""The system's permission for Claudio to stop the screen reader talking when
the user starts to speak (`voice.channels.silencer`), asked for once, from a
Claudio window the user has just spoken to, where the system's own prompt
comes up in front.

The platform supplies:
  - `NEEDED`: whether the system has such a permission at all.
  - `granted()`: whether Claudio has it now.
  - `ask()`: raise the system's prompt for it. Call on the UI thread of the
    app in front, or the prompt opens behind other windows.
  - `open_settings()`: open the system's page where it is turned on.
"""

import sys


if sys.platform == "win32":
    from win.stop_reader_permission import NEEDED, ask, granted, open_settings
elif sys.platform == "darwin":
    from mac.stop_reader_permission import NEEDED, ask, granted, open_settings
else:
    raise ImportError(f"No screen reader permission on {sys.platform}: the "
                      "Windows one is win/stop_reader_permission.py")
