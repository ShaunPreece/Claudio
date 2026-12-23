"""The voice's ways of speaking outside the app's own window: the system's
voice, for the assistant when its natural voice is not there, and the user's
screen reader, to stop it talking over the user and to speak the listen lock's
lines.

A channel has `name`, `available()`, `speak(text, interrupt=False,
poll=None)`, `silence()` and `close()` (see `win.selfdrive.speech.Channel`),
plus four answers:
  - `blocks_until_spoken`: `speak` returns only once the words are said.
  - `stops_by_poll`: `speak` is cut short by its `poll`, on the thread that
    is speaking. `silence()` from another thread is for the rest.
  - `takes_volume`: `speak` takes `volume`, a share of the normal level.
  - `cut_off`: the user stopped the last line before its end. Asked only of
    `reader()`'s channel, when it is one that blocks.

The platform supplies:
  - `speech_thread()`: a context manager that readies the thread it is
    entered on for these channels, held for as long as the thread uses them.
  - `system_voice(voice_name, rate)`: the system's voice channel, or another
    that can speak when there is none, or None. `voice_name` is a name from
    `system_voices.names()` or a part of one; `rate` runs from -10 to 10.
  - `READER_TAKES_LINES`: whether a screen reader can be given a line from a
    process that is not in front. Where it cannot (VoiceOver), the window
    the line is for gives it, and `reader()` is always None.
  - `reader()`: the running screen reader that can be given a line, or None.
  - `silencer(excluding=None)`: something whose `silence()` stops the user's
    screen reader, or None. `excluding` names the reader being spoken
    through, whose own speaking already interrupts it.
  - `reader_watch(text)`: for a line about to be spoken in the system
    voice, something whose `started()` says the user's screen reader has
    begun talking since the line began, which the silence before the line
    cannot prevent. Polled while the line is spoken.
  - `SILENCED_ALONE`: a reader channel class whose silence is sent from a
    thread of its own, because its `speak` holds the speaking thread to the
    end of a line; or None.
"""

import sys


if sys.platform == "win32":
    from win.speech_channels import (
        READER_TAKES_LINES,
        SILENCED_ALONE,
        reader,
        reader_watch,
        silencer,
        speech_thread,
        system_voice,
    )
elif sys.platform == "darwin":
    from mac.speech_channels import (
        READER_TAKES_LINES,
        SILENCED_ALONE,
        reader,
        reader_watch,
        silencer,
        speech_thread,
        system_voice,
    )
else:
    raise ImportError(f"No speech channels on {sys.platform}: the Windows "
                      "ones are win/speech_channels.py")
