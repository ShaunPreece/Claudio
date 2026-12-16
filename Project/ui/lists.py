"""The list box and dropdown every Claudio dialog uses in place of wx.ListBox
and wx.Choice: each raises its change event for a selection made through an
accessibility API as well as by keyboard or mouse.

The platform supplies `ListBox` and `Choice`, subclasses of wx.ListBox and
wx.Choice.
"""

import sys


if sys.platform == "win32":
    from win.lists import Choice, ListBox
elif sys.platform == "darwin":
    from mac.lists import Choice, ListBox
else:
    raise ImportError(f"No lists for {sys.platform}: the Windows ones are "
                      "win/lists.py")
