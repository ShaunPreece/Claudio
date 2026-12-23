"""The natural voice: settings, playback and the channel, with a fake model
and a fake sound device so nothing is heard or downloaded."""

import threading
import time

import numpy as np
import pytest

from helpers import settle
from voice import kokoro


@pytest.fixture(autouse=True)
def _quiet_log(monkeypatch):
    # Keeps the fakes' loads and failures out of voice.log.
    monkeypatch.setattr(kokoro, "log", lambda *a, **k: None)


def test_no_setting_means_the_natural_default():
    assert kokoro.voice_from_setting(None) == kokoro.DEFAULT_VOICE


def test_settings_name_natural_or_windows_voices():
    assert kokoro.voice_from_setting("kokoro:bf_emma") == "bf_emma"
    assert kokoro.voice_from_setting("kokoro:gone") == kokoro.DEFAULT_VOICE
    assert kokoro.voice_from_setting("Microsoft Hazel Desktop") is None
    assert kokoro.voice_from_setting(kokoro.WINDOWS_DEFAULT) is None
    assert kokoro.voice_from_setting(
        kokoro.setting_for("am_adam")) == "am_adam"


def test_the_shared_rate_runs_from_half_to_double_speed():
    assert kokoro.speed_for(0) == 1
    assert kokoro.speed_for(10) == 2
    assert kokoro.speed_for(-10) == 0.5
    assert kokoro.speed_for(25) == 2


def test_british_voices_use_british_pronunciation():
    assert kokoro.lang_for("bm_george") == "en-gb"
    assert kokoro.lang_for("af_nicole") == "en-us"


class Stream:
    def __init__(self, log, delay=0.0):
        self.log, self.delay, self.closed = log, delay, False

    def write(self, block):
        self.log.append(len(block))
        time.sleep(self.delay)

    def flush(self):
        pass

    def close(self):
        self.closed = True


class Device:
    """Hands out Streams and remembers them."""

    def __init__(self, delay=0.0):
        self.streams, self.written, self.delay = [], [], delay

    def __call__(self):
        stream = Stream(self.written, self.delay)
        self.streams.append(stream)
        return stream


class Model:
    def __init__(self, seconds=0.2):
        self.seconds = seconds
        self.said = []

    def create(self, text, voice, speed, lang):
        self.said.append((text, voice, lang))
        return np.zeros(int(kokoro.SAMPLE_RATE * self.seconds),
                        dtype=np.float32), kokoro.SAMPLE_RATE


def test_a_sentence_is_queued_and_played_in_short_blocks():
    device, model = Device(), Model(seconds=0.2)
    channel = kokoro.KokoroChannel("bf_emma", load=lambda: model,
                                   player=kokoro.Player(device))
    assert channel.speak("Hello there.") is True
    assert model.said == [("Hello there.", "bf_emma", "en-gb")]
    assert settle(lambda: sum(device.written) == int(kokoro.SAMPLE_RATE * 0.2))
    assert max(device.written) <= kokoro.Player.BLOCK
    channel.close()


def test_silence_cuts_a_clip_short():
    device = Device(delay=0.02)
    channel = kokoro.KokoroChannel("af_nicole", load=lambda: Model(seconds=2),
                                   player=kokoro.Player(device))
    channel.speak("A long sentence.")
    assert settle(lambda: device.written)
    channel.silence()
    assert settle(lambda: not channel.playing)
    played = sum(device.written)
    time.sleep(0.2)
    assert sum(device.written) == played < kokoro.SAMPLE_RATE * 2
    channel.close()


def test_playing_until_the_last_clip_is_heard():
    # speak() returns once the clip is queued; a caller waiting for quiet
    # must still see it playing until it has been written out.
    device = Device(delay=0.02)
    channel = kokoro.KokoroChannel("af_nicole", load=lambda: Model(seconds=0.5),
                                   player=kokoro.Player(device))
    assert not channel.playing
    channel.speak("A sentence.")
    assert channel.playing
    assert settle(lambda: not channel.playing)
    assert sum(device.written) == int(kokoro.SAMPLE_RATE * 0.5)
    channel.close()


def test_a_sentence_silenced_during_synthesis_is_not_played():
    device = Device()
    channel = kokoro.KokoroChannel("af_nicole", load=lambda: Model(),
                                   player=kokoro.Player(device))
    assert channel.speak("Too late.", poll=lambda: True) is False
    time.sleep(0.1)
    assert device.written == []
    channel.close()


def test_punctuation_alone_is_never_sent_to_the_model():
    model = Model()
    channel = kokoro.KokoroChannel("af_nicole", load=lambda: model,
                                   player=kokoro.Player(Device()))
    assert channel.speak("...") is True
    assert model.said == []
    channel.close()


def test_a_model_that_cannot_load_says_so():
    def broken():
        raise RuntimeError("no model")

    channel = kokoro.KokoroChannel("af_nicole", load=broken,
                                   player=kokoro.Player(Device()))
    with pytest.raises(kokoro.KokoroUnavailable):
        channel.speak("Hello.")
    channel.close()


def test_the_model_is_loaded_once_and_dropped_after_a_quiet_spell(monkeypatch):
    monkeypatch.setattr(kokoro, "UNLOAD_AFTER_S", 0.1)
    loads = []

    def load():
        loads.append(1)
        return Model(seconds=0.01)

    channel = kokoro.KokoroChannel("af_nicole", load=load,
                                   player=kokoro.Player(Device()))
    channel.speak("One.")
    channel.speak("Two.")
    assert len(loads) == 1
    assert settle(lambda: channel._engine is None)
    channel.speak("Three.")
    assert len(loads) == 2
    channel.close()


def test_the_sound_device_is_closed_when_nothing_has_played_for_a_while(
        monkeypatch):
    # An open output stream keeps Windows from sleeping.
    monkeypatch.setattr(kokoro.Player, "CLOSE_AFTER_S", 0.1)
    device = Device()
    player = kokoro.Player(device)
    player.play(np.zeros((100, 1), dtype=np.float32), player.generation)
    assert settle(lambda: device.streams and device.streams[0].closed)
    player.play(np.zeros((100, 1), dtype=np.float32), player.generation)
    assert settle(lambda: len(device.streams) == 2)
    player.close()


def test_a_device_lost_mid_clip_costs_that_clip_only():
    class Lost(Stream):
        def write(self, block):
            raise OSError("device gone")

    opened = []

    def open_stream():
        stream = Lost([]) if not opened else Stream(written)
        opened.append(stream)
        return stream

    written = []
    player = kokoro.Player(open_stream)
    player.play(np.zeros((100, 1), dtype=np.float32), player.generation)
    player.play(np.zeros((100, 1), dtype=np.float32), player.generation)
    assert settle(lambda: written == [100])
    assert opened[0].closed
    assert not player.failed
    player.close()


def test_a_device_that_will_not_open_hands_over_to_the_windows_voice():
    def no_device():
        raise OSError("no output device")

    model = Model(seconds=0.01)
    player = kokoro.Player(no_device)
    channel = kokoro.KokoroChannel("af_nicole", load=lambda: model,
                                   player=player)
    channel.speak("One.")
    assert settle(lambda: player.failed)
    with pytest.raises(kokoro.KokoroUnavailable):
        channel.speak("Two.")
    channel.close()


def test_loading_ahead_happens_off_the_calling_thread():
    loaded_on = []

    def load():
        loaded_on.append(threading.current_thread())
        return Model()

    channel = kokoro.KokoroChannel("af_nicole", load=load,
                                   player=kokoro.Player(Device()))
    channel.prepare()
    assert settle(lambda: loaded_on)
    assert loaded_on[0] is not threading.current_thread()
    channel.close()


def test_a_model_loaded_ahead_and_never_spoken_with_is_dropped(monkeypatch):
    # The voice key loads ahead even when the reply goes to a project window,
    # which the screen reader speaks, so nothing may ever be said.
    monkeypatch.setattr(kokoro, "UNLOAD_AFTER_S", 0.1)
    channel = kokoro.KokoroChannel("af_nicole", load=lambda: Model(),
                                   player=kokoro.Player(Device()))
    channel.prepare()
    assert settle(lambda: channel._engine is not None)
    assert settle(lambda: channel._engine is None)
    channel.close()


def test_a_load_ahead_that_fails_is_not_an_unhandled_error(monkeypatch):
    failures = []
    monkeypatch.setattr(threading, "excepthook", failures.append)

    def broken():
        raise RuntimeError("no model")

    channel = kokoro.KokoroChannel("af_nicole", load=broken,
                                   player=kokoro.Player(Device()))
    channel.prepare()
    # Joined rather than slept on: the check means something only once the
    # load has run and failed. Thread.start returns after the thread is
    # registered, so it is always found here unless it has already finished.
    for thread in threading.enumerate():
        if thread.name == "voice-kokoro-load":
            thread.join(timeout=5)
            assert not thread.is_alive()
    assert failures == []
    channel.close()


def test_the_natural_voice_is_raised_to_a_steady_peak():
    quiet = np.array([0.0, 0.3, -0.45], dtype="float32")
    assert abs(float(np.max(np.abs(kokoro.normalised(quiet)))) - kokoro.PEAK) < 1e-6
    # Already loud: left alone, never lowered.
    loud = np.array([0.95, -0.2], dtype="float32")
    assert np.array_equal(kokoro.normalised(loud), loud)
    # Near silence is not raised to full volume.
    hush = np.array([0.01], dtype="float32")
    assert float(kokoro.normalised(hush)[0]) < 0.05
    assert kokoro.normalised(np.zeros(0, dtype="float32")).size == 0


def test_a_quieter_line_is_scaled_after_normalising():
    class Quiet(Model):
        def create(self, text, voice, speed, lang):
            return (np.array([0.3, -0.45], dtype="float32"),
                    kokoro.SAMPLE_RATE)

    class Peaks(Stream):
        def write(self, block):
            self.log.append(float(np.max(np.abs(block))))

    peaks = []
    channel = kokoro.KokoroChannel("af_nicole", load=Quiet,
                                   player=kokoro.Player(lambda: Peaks(peaks)))
    channel.speak("A tick under everything else.", volume=0.5)
    assert settle(lambda: peaks)
    assert abs(peaks[0] - kokoro.PEAK / 2) < 1e-6
    channel.close()


def test_a_stop_drops_what_the_device_has_queued():
    """A Mac's engine holds a few blocks ahead, which a stop would otherwise
    let play out."""
    flushed = []

    class Queued(Stream):
        def flush(self):
            flushed.append(True)

    started = threading.Event()

    class Slow(Queued):
        def write(self, block):
            started.set()
            super().write(block)

    written = []
    player = kokoro.Player(lambda: Slow(written, delay=0.02))
    player.play(np.zeros((kokoro.Player.BLOCK * 50, 2), dtype=np.float32),
                player.generation)
    assert started.wait(2)
    player.stop()
    assert settle(lambda: flushed == [True])
    player.close()
