"""The picture of Claudio's item in the notification area or the menu bar.

The platform supplies:
  - `dress(icon)`: called after each `wx.adv.TaskBarIcon.SetIcon`, which
    sets the picture afresh. Gives the item the system's own picture for
    Claudio where wx cannot.
"""

import sys


if sys.platform == "win32":
    from win.tray_image import dress
elif sys.platform == "darwin":
    from mac.tray_image import dress
else:
    raise ImportError(f"No tray picture on {sys.platform}: the Windows one is "
                      "win/tray_image.py")
