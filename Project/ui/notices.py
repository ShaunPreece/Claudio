"""The listen lock's notice (`MainFrame.show_notice`): a message dialog with a
checkbox, opened at another process's request, which may be refused the
foreground.

The platform supplies:
  - `log_front(title)`: log whether the notice titled `title` is in front.
    Run from a timer on the UI thread while it is open.
  - `cancel(title)`: press Cancel on the open notice titled `title`. Run
    from a timer on the UI thread while it is open.
"""

import sys


if sys.platform == "win32":
    from win.notices import cancel, log_front
elif sys.platform == "darwin":
    from mac.notices import cancel, log_front
else:
    raise ImportError(f"No notices for {sys.platform}: the Windows ones are "
                      "win/notices.py")
