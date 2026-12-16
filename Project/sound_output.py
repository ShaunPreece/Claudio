"""Where the Voice Assistant's natural voice (`voice.kokoro.Player`) is
played: a stream to the default output device.

The platform supplies:
  - `open_stream(samplerate)`: a started two-channel float32 stream, with
    `write(block)`, which blocks while enough is already queued, so a stop
    is heard within a block; `flush()`, dropping what is queued; and
    `close()`. Raises OSError when there is no device to play to, and its
    `write` raises one once the device has gone.
"""

import sys


if sys.platform == "win32":
    from win.sound_output import open_stream
elif sys.platform == "darwin":
    from mac.sound_output import open_stream
else:
    raise ImportError(f"No sound output on {sys.platform}: the Windows one "
                      "is win/sound_output.py")
