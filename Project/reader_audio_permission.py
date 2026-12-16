"""The system's permission for Claudio to hear when the screen reader goes
quiet, so it knows when a line it handed over has been spoken. Offered once,
with a Claudio window in front and the screen reader on, before the system's
own prompt, which otherwise comes up unannounced the first time Claudio
listens.

The platform supplies:
  - `NEEDED`: whether the system has such a permission at all.
  - `reader_on()`: whether the screen reader that needs it is running.
  - `allow()`: record that the user agreed and raise the system's prompt.
    Call on the UI thread of the app in front, or the prompt opens behind.
  - `open_settings()`: open the system's page where it is turned on.
"""

import sys


if sys.platform == "win32":
    from win.reader_audio_permission import (
        NEEDED,
        allow,
        open_settings,
        reader_on,
    )
elif sys.platform == "darwin":
    from mac.reader_audio_permission import (
        NEEDED,
        allow,
        open_settings,
        reader_on,
    )
else:
    raise ImportError(f"No reader audio permission on {sys.platform}: the "
                      "Windows one is win/reader_audio_permission.py")
