"""The headset's own mute, where the system reports it, so the listen lock
mutes with it as it does when "mute" is said.

The platform supplies `follow(on_change)`: from now until `stop()` on what
it returns, `on_change(muted)` is called, on any thread, each time the user
mutes or unmutes with the headset's own control. Never raises; where the
system reports nothing, `on_change` is simply never called.
"""

import sys


if sys.platform == "win32":
    from win.mic_mute import follow
elif sys.platform == "darwin":
    from mac.mic_mute import follow
else:
    raise ImportError(f"No headset mute for {sys.platform}: the Windows one "
                      "is win/mic_mute.py")
