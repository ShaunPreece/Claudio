"""The system permissions Claudio's features need, asked for together during
first-run setup (`ui.permission_setup`), each explained before the system's
own prompt, rather than one at a time whenever a feature first needs one.

The platform supplies:
  - `NEEDED`: whether the system asks for any such permission.
  - `steps(voice, assistant, self_drive)`: the `Step` for each permission
    those features need, in the order they are asked for. A step whose
    permission is already given is left out.
  - `every_step()`: every permission, given or not, for App settings'
    Permissions tab.
  - `settings_open()`: whether the system's settings app is open.
  - `close_settings()`: close it, once setup is done with it.

A `Step` (`permission_step.Step`) names the permission, says why Claudio
needs it and what happens on Continue, asks for it, and says whether it is
given now where the system will tell.
"""

import sys


if sys.platform == "win32":
    from win.permissions import (
        NEEDED,
        close_settings,
        every_step,
        settings_open,
        steps,
    )
elif sys.platform == "darwin":
    from mac.permissions import (
        NEEDED,
        close_settings,
        every_step,
        settings_open,
        steps,
    )
else:
    raise ImportError(f"No permissions on {sys.platform}: the Windows ones "
                      "are win/permissions.py")
