"""The system's default microphone and speakers as they are now, for
`voice.audio_streams` to tell when they have changed since PortAudio last
read them.

The platform supplies:
  - `defaults()`: (input, output), each an (identity, name) pair, or None
    where the system will not say. The identity stays the same for as long
    as the device is the same one; the name is what the user calls it.
  - `input_is_bluetooth()`: whether the default microphone is a Bluetooth
    one, None where the system will not say. Opening a Bluetooth headset's
    microphone switches it to its headset mode, and its sound drops out
    while that happens.
  - `input_is_wired_headset()`: whether the default microphone and speakers
    are the two halves of one headset that is not Bluetooth, None where the
    system will not say. Its sound drops out too, for less long.
"""

import sys


if sys.platform == "win32":
    from win.sound_devices import (
        defaults,
        input_is_bluetooth,
        input_is_wired_headset,
    )
elif sys.platform == "darwin":
    from mac.sound_devices import (
        defaults,
        input_is_bluetooth,
        input_is_wired_headset,
    )
else:
    raise ImportError(f"No sound devices on {sys.platform}: the Windows "
                      "ones are win/sound_devices.py")
