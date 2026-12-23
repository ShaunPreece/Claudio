"""Cutting an always-open microphone into utterances, for the listen lock.

Push to talk has a start the user chose; an open microphone does not, so
speech has to be found in the stream. The level against the room
(`endpoint.Room`) proposes it, and Silero VAD (`is_speech`) confirms it before
anything is acted on: an open microphone hears doors, beeps and footsteps,
which the level alone takes for speech, and Whisper turns noise into "Thank
you."

`STARTED` is reported as soon as speech is confirmed, which is when Claudio
stops talking. `HEARD` carries the whole utterance once the user has been
quiet for `quiet_after_s`: by the level, or by Silero where other sounds keep
the level up (`endpoint.LastVoice`).

Pure: fed blocks of samples, returns events. Run it on a thread of its own,
never PortAudio's callback, since it calls Silero.
"""

from collections import deque

import numpy as np

from .endpoint import (
    FRAME_S,
    SPEECH_ONSET_S,
    TAIL_S,
    Frames,
    LastVoice,
    Room,
)


STARTED = "started"
HEARD = "heard"
# The speech ended with nothing more to hand over: the user stopped as a part
# was cut off at `MAX_UTTERANCE_S`, so what followed it holds no voice.
ENDED = "ended"

# Kept from before speech is noticed, so the first syllable is not clipped:
# the level only notices speech once the onset frames have been heard.
PRE_ROLL_S = 0.5

# Speech is proposed when this many frames of the last `ONSET_WINDOW_S` stand
# out from the room. A window rather than a running total, which on an open
# microphone would add up scattered clicks over minutes into speech.
ONSET_WINDOW_S = 0.3

# How much speech is heard before Silero is asked about it. Enough for it to
# tell a voice from a knock; short enough that Claudio stops talking at once.
CONFIRM_S = 0.25

# A single utterance is cut off here and sent, rather than growing for as
# long as somebody talks. Whisper itself works in 30 second windows.
MAX_UTTERANCE_S = 60

# How much of the most recent sound `recent` describes.
RECENT_S = 3

_WAITING, _PROPOSED, _SPEAKING = range(3)


class _Audio:
    """Samples held as the blocks they came in, joined only when asked for:
    joining at every block would copy a whole utterance a hundred times a
    second."""

    def __init__(self):
        self._blocks = []

    def append(self, block):
        self._blocks.append(block)

    def upto(self, end):
        if not self._blocks:
            return np.zeros(0, dtype=np.float32)
        joined = np.concatenate(self._blocks)
        self._blocks = [joined]
        return joined[:end]

    def drop(self, count):
        while count > 0 and self._blocks:
            first = self._blocks[0]
            if len(first) <= count:
                self._blocks.pop(0)
                count -= len(first)
            else:
                self._blocks[0] = first[count:]
                count = 0


class Utterances:
    def __init__(self, sample_rate, quiet_after_s, is_speech=None,
                 voice_end=None):
        """`is_speech(audio)`: True if the samples hold a voice. None takes
        every proposal as speech. `voice_end`: see `LastVoice`; None goes by
        the level alone."""
        self._frames = Frames(sample_rate)
        self._room = Room()
        self._quiet = int(quiet_after_s * sample_rate)
        self._pre_roll = int(PRE_ROLL_S * sample_rate)
        self._confirm = int(CONFIRM_S * sample_rate)
        self._max = int(MAX_UTTERANCE_S * sample_rate)
        self._tail = int(TAIL_S * sample_rate)
        self._onset_frames = round(SPEECH_ONSET_S / FRAME_S)
        self._is_speech = is_speech or (lambda _audio: True)
        self._voice = (LastVoice(sample_rate, quiet_after_s, voice_end)
                       if voice_end else None)
        self._audio = _Audio()
        # Positions are sample indexes into `_audio`.
        self._measured = 0
        self._recent = deque(maxlen=round(ONSET_WINDOW_S / FRAME_S))
        # (level, judged speech) for each frame of the last `RECENT_S`.
        self._judged = deque(maxlen=round(RECENT_S / FRAME_S))
        self._state = _WAITING
        self._proposed_at = 0
        self._last_speech = 0
        # The utterance follows on from a part cut off at the length limit.
        self._continued = False

    @property
    def speaking(self):
        """Speech has been confirmed and has not yet ended."""
        return self._state == _SPEAKING

    def feed(self, block):
        """Measure a block of mono samples. Returns a list of events:
        (STARTED, None), (HEARD, the utterance's samples) and
        (ENDED, None)."""
        events = []
        self._audio.append(block)
        if self._voice is not None:
            self._voice.feed(block)
        for rms in self._frames.levels(block):
            self._measured += self._frames.size
            speech = self._room.is_speech(rms)
            self._judged.append((rms, speech))
            event = self._step(speech)
            if event is not None:
                events.append(event)
        if (self._state == _SPEAKING and self._voice is not None
                and self._voice.gone()):
            events.append(self._finish(self._measured - self._voice.since))
        if self._state == _WAITING:
            self._drop_before(self._measured - self._pre_roll)
        return events

    def _step(self, speech):
        if self._state == _WAITING:
            self._recent.append(speech)
            if sum(self._recent) >= self._onset_frames:
                self._state = _PROPOSED
                self._proposed_at = self._last_speech = self._measured
            return None
        if speech:
            self._last_speech = self._measured
        if self._state == _PROPOSED:
            if self._measured - self._proposed_at < self._confirm:
                return None
            if self._is_speech(self._audio.upto(self._measured)):
                self._state = _SPEAKING
                if self._voice is not None:
                    self._voice.heard_now()
                return STARTED, None
            self._wait_again(self._measured)
            return None
        if self._measured >= self._max:
            # Still talking: the next part follows on with no pre-roll, which
            # would repeat the end of this one.
            utterance = self._audio.upto(self._measured).copy()
            self._drop_before(self._measured)
            self._continued = True
            return HEARD, utterance
        if self._measured - self._last_speech >= self._quiet:
            return self._finish(self._last_speech)
        return None

    def _finish(self, last_speech):
        """End the utterance, whose speech stopped at `last_speech`. Before 0
        when that was in a part already handed over."""
        end = min(max(last_speech + self._tail, 0), self._measured)
        utterance = self._audio.upto(end).copy()
        continued = self._continued
        self._wait_again(self._measured)
        if continued and not (len(utterance) and self._is_speech(utterance)):
            return ENDED, None
        return HEARD, utterance

    def flush(self):
        """The utterance being heard, ended before the quiet spell that would
        have ended it, or None if none was. Not while `feed` may run."""
        if self._state != _SPEAKING:
            return None
        _event, utterance = self._finish(self._last_speech)
        return utterance

    def recent(self):
        """The last `RECENT_S` as judged against the room, for the log of an
        utterance that would not end."""
        over = sum(speech for _rms, speech in self._judged)
        loudest = max((rms for rms, _speech in self._judged), default=0.0)
        return (f"room {self._room.level or 0.0:.4f}, {over} of "
                f"{len(self._judged)} frames in the last {RECENT_S} s taken "
                f"as speech, loudest {loudest:.4f}")

    def _wait_again(self, at):
        self._state = _WAITING
        self._continued = False
        self._recent.clear()
        self._drop_before(at - self._pre_roll)

    def _drop_before(self, position):
        """Forget the samples before `position`, keeping positions in step."""
        if position <= 0:
            return
        self._audio.drop(position)
        self._measured -= position
        self._proposed_at -= position
        self._last_speech -= position
