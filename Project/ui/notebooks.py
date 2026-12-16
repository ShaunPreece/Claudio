"""The tabbed page control every Claudio dialog uses in place of wx.Notebook:
a key moves to the next and previous tab from anywhere in the dialog, on
every system. Which key is the platform's: Control+Tab on Windows, Command
and the square brackets on a Mac.

The platform supplies `Notebook`, a subclass of wx.Notebook.
"""

import sys


if sys.platform == "win32":
    from win.notebooks import Notebook
elif sys.platform == "darwin":
    from mac.notebooks import Notebook
else:
    raise ImportError(f"No notebooks for {sys.platform}: the Windows one is "
                      "win/notebooks.py")
