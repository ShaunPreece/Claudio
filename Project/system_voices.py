"""The system's own text-to-speech voices, by name, for App settings to offer
as the assistant's and Self Drive's voices.

The platform supplies `names()`: the installed voices' names, or [] when the
system cannot list them. Never raises.
"""

import sys


if sys.platform == "win32":
    from win.system_voices import names
elif sys.platform == "darwin":
    from mac.system_voices import names
else:
    raise ImportError(f"No system voices on {sys.platform}: the Windows ones "
                      "are win/system_voices.py")
