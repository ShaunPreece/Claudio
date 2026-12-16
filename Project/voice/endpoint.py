"""Hearing that the user has stopped talking, from the microphone's level.

The level is measured in short frames and compared with the room's own
background level, which is followed as the recording goes: it falls at once to
the quietest frame heard and creeps up slowly, so a fan or hum that is there
throughout is treated as the room rather than as endless speech.

Fed from PortAudio's callback thread, so `feed` does only arithmetic on the
block it is given.
"""

import numpy as np


FRAME_S = 0.03

# A frame this many times louder than the room is speech, about 10 dB.
SPEECH_RATIO = 3.0

# No frame quieter than this is speech, however quiet the room. A microphone
# that delivers near digital silence would otherwise make its own hiss speech.
MIN_SPEECH_RMS = 0.003

# The lowest the room level can go, for the same reason.
MIN_ROOM_RMS = 0.0005

# How fast the room level creeps up, as a factor per second (about 3.5 dB).
# Slow enough that the gaps between words keep it at the room, fast enough
# that a noise starting mid-recording stops counting as speech in seconds.
ROOM_RISE_PER_S = 1.5

# The start cue plays as the microphone opens. Through speakers it reaches the
# microphone, so it is not taken as the user starting to speak.
CUE_S = 0.3

# Speech has begun once this much of it has been heard: three frames, so a key
# click (one or two) is not speech. Kept this short because the loud part of a
# one-syllable answer such as "yes" can be under 0.2 s, and speech that never
# reaches the onset ends as nothing said. A cough does reach it, and is left to
# Whisper's own rejection.
SPEECH_ONSET_S = 0.09

# Kept after the last speech when the recording is trimmed, so a soft last
# syllable is not clipped.
TAIL_S = 0.5

QUIET = "quiet after speech"
NOTHING_SAID = "nothing said"


class Frames:
    """Cuts a stream of sample blocks into `FRAME_S` frames and measures each.
    A block's last part frame is held for the next block."""

    def __init__(self, sample_rate):
        self.size = int(FRAME_S * sample_rate)
        self._pending = np.zeros(0, dtype=np.float32)

    def levels(self, block):
        """The RMS level of each whole frame completed by `block`."""
        samples = (np.concatenate((self._pending, block)) if len(self._pending)
                   else block)
        whole = len(samples) - len(samples) % self.size
        frames = samples[:whole].reshape(-1, self.size)
        self._pending = samples[whole:].copy()
        rms = np.sqrt(np.mean(np.square(frames, dtype=np.float64), axis=1))
        return [float(level) for level in rms]


class Room:
    """The room's background level, followed frame by frame, and whether a
    frame stands out from it as speech."""

    def __init__(self):
        self._rise = ROOM_RISE_PER_S ** FRAME_S
        self.level = None

    def is_speech(self, rms):
        """Follow the room with this frame, then judge it against the room."""
        if self.level is None:
            self.level = max(rms, MIN_ROOM_RMS)
        else:
            self.level = max(min(self.level * self._rise, rms), MIN_ROOM_RMS)
        return rms >= max(self.level * SPEECH_RATIO, MIN_SPEECH_RMS)


class EndOfSpeech:
    def __init__(self, sample_rate, wait_for_speech_s, quiet_after_s):
        """`wait_for_speech_s`: how long to wait for speech to begin.
        `quiet_after_s`: how long a quiet spell after speech ends it. Either
        0 never ends the recording that way."""
        self._rate = sample_rate
        self._frames = Frames(sample_rate)
        self._room = Room()
        self._wait = int(wait_for_speech_s * sample_rate)
        self._quiet = int(quiet_after_s * sample_rate)
        self._cue = int(CUE_S * sample_rate)
        self._onset = int(SPEECH_ONSET_S * sample_rate)
        self._seen = 0             # samples measured so far
        self._speech = 0           # samples of speech heard
        self._last_speech = None   # sample index where the last speech ended
        self.peak = 0.0
        self.ended = None          # QUIET or NOTHING_SAID once it has ended

    @property
    def enabled(self):
        return bool(self._wait or self._quiet)

    @property
    def room(self):
        return self._room.level or 0.0

    @property
    def speech_s(self):
        """Seconds of speech heard, the measure `SPEECH_ONSET_S` is set from."""
        return self._speech / self._rate

    def feed(self, block):
        """Measure a block of mono samples. Returns QUIET or NOTHING_SAID on
        the block that ends the recording, otherwise None."""
        if self.ended or not self.enabled:
            return None
        for rms in self._frames.levels(block):
            self._measure(rms)
            if self.ended:
                return self.ended
        return None

    def _measure(self, rms):
        self._seen += self._frames.size
        speech = self._room.is_speech(rms)
        if self._seen <= self._cue:
            return
        if speech:
            self._speech += self._frames.size
            self._last_speech = self._seen
            self.peak = max(self.peak, rms)
        if self._speech >= self._onset:
            if self._quiet and self._seen - self._last_speech >= self._quiet:
                self.ended = QUIET
        elif self._wait and self._seen >= self._wait:
            self.ended = NOTHING_SAID

    def trimmed(self, audio):
        """`audio` without the quiet spell that ended it, keeping `TAIL_S`."""
        if self.ended != QUIET or self._last_speech is None:
            return audio
        return audio[:self._last_speech + int(TAIL_S * self._rate)]
