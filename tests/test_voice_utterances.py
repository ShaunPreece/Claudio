"""The listen lock's open microphone: speech found in a stream, confirmed, and
cut into utterances. Synthetic sound, no microphone."""

import queue
import sys
import threading
from types import SimpleNamespace

import numpy as np
import pytest

from helpers import settle
from voice import utterances as cut
from voice.utterances import ENDED, HEARD, PRE_ROLL_S, STARTED, Utterances


RATE = 16000
BLOCK = 480


def _noise(seconds, level):
    """Noise at `level`, the same for every call, so a sound never depends on
    which tests ran before."""
    rng = np.random.default_rng(1)
    return (rng.standard_normal(int(seconds * RATE)) * level).astype(np.float32)


def room(seconds):
    return _noise(seconds, 0.001)


def voice(seconds):
    return _noise(seconds, 0.05)


def run(audio, quiet_after_s=1.0, is_speech=None):
    """Events in order, as (event, seconds of audio carried or None)."""
    cutter = Utterances(RATE, quiet_after_s, is_speech)
    events = []
    for start in range(0, len(audio), BLOCK):
        for event, value in cutter.feed(audio[start:start + BLOCK]):
            events.append((event, len(value) / RATE if event == HEARD
                           else None))
    return events


def test_speech_then_quiet_is_one_utterance():
    events = run(np.concatenate([room(1), voice(1), room(2)]))
    assert [e for e, _s in events] == [STARTED, HEARD]
    # The pre-roll before the onset, the speech, and a short tail: never the
    # whole quiet spell.
    assert 1.4 < events[1][1] < 2.2


def test_a_pause_shorter_than_the_quiet_spell_does_not_split_it():
    events = run(np.concatenate([room(1), voice(0.6), room(0.6), voice(0.6),
                                 room(2)]))
    assert [e for e, _s in events] == [STARTED, HEARD]


def test_two_remarks_far_apart_are_two_utterances():
    events = run(np.concatenate([room(1), voice(0.6), room(2), voice(0.6),
                                 room(2)]))
    assert [e for e, _s in events] == [STARTED, HEARD, STARTED, HEARD]


def test_an_utterance_cut_short_is_flushed_once():
    cutter = Utterances(RATE, 1.0)
    audio = np.concatenate([room(1), voice(1)])
    for start in range(0, len(audio), BLOCK):
        cutter.feed(audio[start:start + BLOCK])
    assert cutter.speaking
    assert "taken as speech" in cutter.recent()
    flushed = cutter.flush()
    # The pre-roll and the speech so far.
    assert 1.0 < len(flushed) / RATE < 1.6
    assert not cutter.speaking and cutter.flush() is None


def test_a_click_is_not_speech():
    events = run(np.concatenate([room(1), voice(0.05), room(2)]))
    assert events == []


def bang(seconds):
    return _noise(seconds, 0.5)


def test_a_sound_silero_turns_down_is_dropped_and_speech_after_it_heard():
    asked = []

    def is_speech(audio):
        # Asked again and again while the bang goes on: each refusal starts
        # the search afresh.
        asked.append(len(audio) / RATE)
        return float(np.abs(audio).max()) < 0.4

    events = run(np.concatenate([room(1), bang(0.6), room(2), voice(0.6),
                                 room(2)]), is_speech=is_speech)
    assert [e for e, _s in events] == [STARTED, HEARD]
    # Asked as soon as there was enough to judge, and given the pre-roll.
    assert asked[0] < PRE_ROLL_S + cut.CONFIRM_S + 0.2


def test_scattered_clicks_never_add_up_to_speech():
    clicks = [np.concatenate([room(0.5), voice(0.03)]) for _ in range(40)]
    assert run(np.concatenate(clicks + [room(1)])) == []


def test_somebody_who_never_stops_is_cut_off_at_the_limit(monkeypatch):
    monkeypatch.setattr(cut, "MAX_UTTERANCE_S", 3)
    events = run(np.concatenate([room(1), voice(7), room(2)]))
    # One start: the parts after a cut carry straight on.
    assert [e for e, _s in events].count(STARTED) == 1
    heard = [s for e, s in events if e == HEARD]
    assert len(heard) == 3 and all(s <= 3.05 for s in heard)
    # Nothing is said twice: the parts add up to the speech and its edges.
    assert sum(heard) < 7 + PRE_ROLL_S + 0.6


def loud(audio):
    """Stands in for Silero: the end of the last sound as loud as `voice`,
    or None."""
    over = np.flatnonzero(np.abs(audio) > 0.08)
    return int(over[-1]) + 1 if len(over) else None


def knocks(seconds):
    """A quiet room with a 30 ms knock, quieter than a voice, every second."""
    audio = room(seconds)
    for at in range(int(seconds)):
        start = int((at + 0.5) * RATE)
        audio[start:start + 480] += _noise(0.03, 0.01)
    return audio


def test_noise_after_speech_does_not_keep_the_utterance_open():
    audio = np.concatenate([room(1), voice(2), knocks(10)])
    # The level alone hears each knock as more speech.
    assert [e for e, _s in run(audio, quiet_after_s=3)] == [STARTED]
    cutter = Utterances(RATE, 3, voice_end=loud)
    heard = {}
    for start in range(0, len(audio), BLOCK):
        for event, samples in cutter.feed(audio[start:start + BLOCK]):
            heard[event] = (start / RATE, samples)
    at, samples = heard[HEARD]
    # Three seconds after the voice, and without the noise that followed it.
    assert 5.9 < at < 6.5
    assert 2.3 < len(samples) / RATE < 3.2


def test_a_voice_back_just_before_the_quiet_spell_is_up_carries_on():
    audio = np.concatenate([room(1), voice(1), knocks(2.9), voice(1),
                            knocks(2)])
    cutter = Utterances(RATE, 3, voice_end=loud)
    events = [event for start in range(0, len(audio), BLOCK)
              for event, _s in cutter.feed(audio[start:start + BLOCK])]
    assert events == [STARTED]


def test_stopping_at_the_length_limit_leaves_nothing_to_recognise(monkeypatch):
    monkeypatch.setattr(cut, "MAX_UTTERANCE_S", 3)

    def is_speech(audio):
        return loud(audio) is not None

    # The voice stops just before the limit, so only quiet follows the part
    # that was cut off.
    events = run(np.concatenate([room(1), voice(2.2), room(3)]),
                 is_speech=is_speech)
    assert [e for e, _s in events] == [STARTED, HEARD, ENDED]
    # One that stops after it is still heard to the end.
    events = run(np.concatenate([room(1), voice(3.5), room(3)]),
                 is_speech=is_speech)
    assert [e for e, _s in events] == [STARTED, HEARD, HEARD]


# ---- the stream -----------------------------------------------------------

class FakeCutter:
    def __init__(self, events):
        self.events = list(events)

    def feed(self, _block):
        return [self.events.pop(0)] if self.events else []


def open_mic(cutter, **callbacks):
    from voice.recorder import OpenMic

    mic = OpenMic(cutter, callbacks.get("started", lambda: None),
                  callbacks.get("heard", lambda _s: None),
                  callbacks.get("lost", lambda _m: None))
    mic._blocks = queue.Queue()
    mic._thread = threading.Thread(target=mic._run, daemon=True)
    mic._thread.start()
    return mic


def test_events_reach_their_callbacks_off_the_audio_thread():
    got = []
    mic = open_mic(FakeCutter([(STARTED, None), (HEARD, np.ones(3))]),
                   started=lambda: got.append(
                       ("started", threading.current_thread().name)),
                   heard=lambda s: got.append(("heard", len(s))))
    for _ in range(3):
        mic._on_audio(np.zeros((BLOCK, 1), dtype=np.float32), BLOCK, None, None)
    assert settle(lambda: len(got) == 2)
    mic.stop()
    assert got[1] == ("heard", 3)
    assert got[0][0] == "started"
    assert got[0][1] != threading.current_thread().name


def test_speech_that_leaves_nothing_is_only_reported_ended():
    from voice.recorder import OpenMic

    got = []
    mic = OpenMic(FakeCutter([(ENDED, None)]), lambda: None, got.append,
                  lambda _m: None, on_ended=lambda: got.append("ended"))
    mic._blocks = queue.Queue()
    mic._thread = threading.Thread(target=mic._run, daemon=True)
    mic._thread.start()
    mic._on_audio(np.zeros((BLOCK, 1), dtype=np.float32), BLOCK, None, None)
    assert settle(lambda: got)
    mic.stop()
    assert got == ["ended"]


def test_a_microphone_that_goes_silent_is_reported_lost(monkeypatch):
    from voice.recorder import OpenMic

    monkeypatch.setattr(OpenMic, "STALLED_S", 0.05)
    lost = []
    mic = open_mic(FakeCutter([]), lost=lost.append)
    assert settle(lambda: lost)
    assert lost == ["The microphone stopped sending sound."]
    mic.stop()


def test_stopping_is_not_reported_as_lost(monkeypatch):
    from voice.recorder import OpenMic

    monkeypatch.setattr(OpenMic, "STALLED_S", 0.05)
    lost = []
    mic = open_mic(FakeCutter([]), lost=lost.append)
    mic.stop()
    assert not mic._thread.is_alive()
    assert lost == []


def fake_sounddevice(monkeypatch, stream_class):
    monkeypatch.setitem(sys.modules, "sounddevice", SimpleNamespace(
        InputStream=stream_class, PortAudioError=OSError))


def test_a_stop_while_the_microphone_opens_waits_and_closes_it(monkeypatch):
    from voice.recorder import OpenMic

    streams, opening, release = [], threading.Event(), threading.Event()

    class Stream:
        def __init__(self, **_kwargs):
            self.closed = False
            streams.append(self)

        def start(self):
            opening.set()
            release.wait(5)

        def stop(self):
            pass

        def close(self):
            self.closed = True

    fake_sounddevice(monkeypatch, Stream)
    mic = OpenMic(FakeCutter([]), lambda: None, lambda _s: None,
                  lambda _m: None)
    starting = threading.Thread(target=mic.start, daemon=True)
    starting.start()
    assert opening.wait(5)
    stopping = threading.Thread(target=mic.stop, daemon=True)
    stopping.start()
    stopping.join(0.2)
    assert stopping.is_alive()     # waiting for the stream to finish opening
    release.set()
    starting.join(5)
    stopping.join(5)
    assert streams[0].closed
    assert not mic._thread.is_alive()


def test_a_stopped_microphone_opens_nothing(monkeypatch):
    from voice.recorder import OpenMic

    opened = []
    fake_sounddevice(monkeypatch, lambda **kwargs: opened.append(kwargs))
    mic = OpenMic(FakeCutter([]), lambda: None, lambda _s: None,
                  lambda _m: None)
    mic.stop()
    mic.start()
    assert opened == []


def test_a_stream_that_will_not_start_is_closed(monkeypatch):
    from voice.recorder import OpenMic, RecorderError

    streams = []

    class Stream:
        def __init__(self, **_kwargs):
            self.closed = False
            streams.append(self)

        def start(self):
            raise OSError("device busy")

        def stop(self):
            pass

        def close(self):
            self.closed = True

    fake_sounddevice(monkeypatch, Stream)
    mic = OpenMic(FakeCutter([]), lambda: None, lambda _s: None,
                  lambda _m: None)
    with pytest.raises(RecorderError, match="device busy"):
        mic.start()
    assert streams[0].closed
