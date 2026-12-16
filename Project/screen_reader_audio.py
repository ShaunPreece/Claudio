"""Hearing when the user's screen reader has finished saying a line, for a
window that must have each line heard whole (`ui.reader_wait`).

The platform supplies:
  - `listener()`: an unstarted listener for the reader's speech, with
    `start()`, `stop()` and `last_sound`, the clock time it was last heard.
  - `has_been_spoken(listener, said_at, now)`: whether a line handed to the
    reader at `said_at` has been read out by `now`.
"""

import sys


if sys.platform == "win32":
    from win.screen_reader_audio import has_been_spoken, listener
elif sys.platform == "darwin":
    from mac.screen_reader_audio import has_been_spoken, listener
else:
    raise ImportError(f"No screen reader audio for {sys.platform}: the "
                      "Windows one is win/screen_reader_audio.py")
