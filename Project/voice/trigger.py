"""The voice key and the listen lock key, heard from any app: a double tap of
Control or Shift, perhaps with the other held (`voice.taps`), or a key
combination (`keys.VoiceKey`).

The tapped key is never swallowed. Control and Shift also silence the screen
reader, which is the right thing to happen as the user starts to speak. A
combination another program already holds is refused, which is the clash a
user changes the key to escape.

The platform supplies:
  - `Trigger(on_trigger, voice_key, on_lock=None, lock_key=None)`: watches
    the keyboard on a thread of its own and calls `on_trigger()` there each
    time the voice key is used, and `on_lock()` for the listen lock key when
    there is one; the caller marshals. `start()` raises
    `voice.taps.TriggerError` when voice's own key cannot be watched;
    `lock_error` then says why the lock key could not be, or is None.
    `stop()` is safe to call more than once and waits for the watcher.
  - `probe(voice_key, role)`: None if this key combination could be had now,
    otherwise a sentence saying why not.
"""

import sys

from . import keys
from .taps import TriggerError  # noqa: F401  (what `Trigger.start` raises)


if sys.platform == "win32":
    from win.voice_trigger import Trigger, probe
elif sys.platform == "darwin":
    from mac.voice_trigger import Trigger, probe
else:
    raise ImportError(f"No voice key for {sys.platform}: the Windows one is "
                      "win/voice_trigger.py")


def why_unavailable(voice_key, role=keys.VOICE):
    """A sentence saying why voice could not use this key if it were turned
    on now, or "". Ask only while voice is off or the key is changing: the
    running voice holds its own key, so probing it names Claudio itself as
    the other program."""
    if voice_key.is_double_tap:
        return ""
    return voice_key.problem() or probe(voice_key, role) or ""
