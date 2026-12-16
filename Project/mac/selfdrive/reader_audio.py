"""Waiting for VoiceOver to stop talking: the counterpart of
`win/selfdrive/reader_audio.py`, heard through a tap on VoiceOver's audio
(`mac.voiceover_tap`).

WITHOUT THE TAP THE WAIT IS CAPPED, not trusted. The fallback, whether
VoiceOver's output is running (`mac.voiceover_audio`), stays on through
silences of 10 seconds and more once VoiceOver has spoken, so a step would
wait out the full cap every time. `UNHEARD_LONGEST` bounds it instead.
"""

import threading
import time

from applog import log
from mac import voiceover_tap
from mac.voiceover_audio import VoiceOverAudio
from selfdrive.reader_wait import LONGEST, POLL
from selfdrive.reader_wait import wait_until_quiet as _wait


# Picked: covers the 0.2 s between VoiceOver's sentences on the tap, and
# VoiceOver beginning to describe a focus move a few tenths of a second
# after it.
QUIET_FOR = 0.5
# The most a step waits when only the output state can be read. Picked:
# VoiceOver's description of a focus move or a paste takes 1 to 2 seconds.
UNHEARD_LONGEST = 3.0


class Listener:
    """Keeps `last_sound` up to date on a thread of its own. VoiceOver off
    reads as silence."""

    def __init__(self, audio=None, clock=time.monotonic, tap=None):
        self._audio = audio or VoiceOverAudio()
        self._tap = tap or voiceover_tap.sounding
        self._clock = clock
        self._stop = threading.Event()
        self._thread = None
        self.last_sound = clock()
        # Whether the last reading came from the tap.
        self.heard = False

    def start(self):
        self.last_sound = self._clock()
        self._thread = threading.Thread(target=self._listen,
                                        name="selfdrive-reader-audio",
                                        daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None

    def _listen(self):
        try:
            while not self._stop.is_set():
                sounding = self._tap()
                self.heard = sounding is not None
                if sounding is None:
                    sounding = self._audio.playing()
                if sounding:
                    self.last_sound = self._clock()
                self._stop.wait(POLL)
        except Exception as exc:
            log(f"reader audio: listening stopped: {type(exc).__name__}: {exc}")


def wait_until_quiet(listener, since=None, check=None, clock=time.monotonic,
                     sleep=time.sleep):
    """`reader_wait.wait_until_quiet` with VoiceOver's gap, `QUIET_FOR`, and
    `UNHEARD_LONGEST` as its limit while the tap cannot hear VoiceOver."""
    return _wait(listener, QUIET_FOR, since=since, check=check, clock=clock,
                 sleep=sleep,
                 longest=LONGEST if listener.heard else UNHEARD_LONGEST)
