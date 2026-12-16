"""macOS's screen reader audio (`screen_reader_audio`): VoiceOver's own sound,
heard through the tap the announcement queue uses (`mac.voiceover_tap`), with
the same idea of finished (`mac.announce.QUIET_FOR`, `STARTS_WITHIN`).

WHERE THE TAP CANNOT TELL, a line counts as read after a fixed pause:
VoiceOver off, System Audio Recording not agreed to, or no sound carried yet.
VoiceOver's output state is no substitute here: it runs 2.5 to 3 seconds
past the speech, longer than the pause.
"""

import threading
import time

from . import voiceover_tap
from .announce import QUIET_FOR, STARTS_WITHIN


_PAUSE = 1.5
_POLL_S = 0.05


class _Listener:
    """`last_sound`, the clock time VoiceOver was last heard, and `tells`,
    whether the tap has answered at all since `start`. `last_sound` starts
    at the moment listening began, so a line said before it is not heard."""

    def __init__(self, clock=time.monotonic, sounding=voiceover_tap.sounding):
        self._clock = clock
        self._sounding = sounding
        self.last_sound = clock()
        self.tells = False
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        self.last_sound = self._clock()
        self._stop.clear()
        self._thread = threading.Thread(target=self._listen,
                                        name="reader-audio", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()

    def _listen(self):
        while not self._stop.is_set():
            heard = self._sounding()
            if heard is not None:
                self.tells = True
                if heard:
                    self.last_sound = self._clock()
            self._stop.wait(_POLL_S)


def listener():
    return _Listener()


def has_been_spoken(listener, said_at, now):
    """As on Windows: sound heard after the line was handed over, then quiet.
    A line that never starts is taken as finished after STARTS_WITHIN."""
    if not listener.tells:
        return now - said_at >= _PAUSE
    if listener.last_sound <= said_at:
        return now - said_at >= STARTS_WITHIN
    return now - listener.last_sound >= QUIET_FOR
