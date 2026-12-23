"""PortAudio's device list is read afresh only when the system's default
devices change, moving the streams that can move and waiting for those
that cannot."""

import sys
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest

import sound_devices
from helpers import settle
from voice import audio_streams, kokoro, recorder


AIRPODS = ("airpods-uid", "AirPods")
DESK = ("desk-uid", "Desk mic")
SPEAKERS = ("speakers-uid", "Speakers")


class Stream:
    def __init__(self, device, **kwargs):
        self.device = device
        self.kwargs = kwargs
        self.closed = False
        self.written = []

    def start(self):
        pass

    def stop(self):
        pass

    def abort(self):
        pass

    def close(self):
        self.closed = True

    def write(self, block):
        self.written.append(block)


@pytest.fixture
def system(monkeypatch):
    """A fake PortAudio, whose streams open on the default it last read, and
    a system whose defaults the test sets."""
    state = SimpleNamespace(defaults=(DESK, SPEAKERS), refreshes=0,
                            restart_fails=0, streams=[])
    state.read = state.defaults

    def opener(kind):
        def make(**kwargs):
            if not fake._initialized:
                raise OSError("PortAudio not initialized")
            device = state.read[0 if kind == "in" else 1]
            stream = Stream(device, **kwargs)
            state.streams.append(stream)
            return stream
        return make

    def terminate():
        if not fake._initialized:
            raise OSError("PortAudio not initialized")
        fake._initialized -= 1

    def initialize():
        if state.restart_fails:
            state.restart_fails -= 1
            raise OSError("PortAudio did not start")
        fake._initialized += 1
        state.refreshes += 1
        state.read = state.defaults

    fake = SimpleNamespace(
        InputStream=opener("in"), OutputStream=opener("out"),
        PortAudioError=OSError, _initialized=1, _terminate=terminate,
        _initialize=initialize)
    monkeypatch.setitem(sys.modules, "sounddevice", fake)
    monkeypatch.setattr(sound_devices, "defaults", lambda: state.defaults)
    monkeypatch.setattr(audio_streams, "_open", [])
    monkeypatch.setattr(audio_streams, "_started", False)
    monkeypatch.setattr(audio_streams, "_seen", None)
    monkeypatch.setattr(audio_streams, "_pending", None)
    monkeypatch.setattr(audio_streams, "_stuck", False)
    monkeypatch.setattr(audio_streams, "SETTLE_S", 0)
    return state


def test_nothing_is_refreshed_while_the_defaults_stay(system):
    first = audio_streams.open_input(lambda *a: None, 16000)
    first.close()
    audio_streams.open_input(lambda *a: None, 16000).close()
    assert system.refreshes == 0 and not audio_streams.refresh()


def test_a_new_default_moves_the_open_microphone_and_says_so(system):
    moved = []
    stream = audio_streams.open_input(lambda *a: None, 16000, movable=True,
                                      on_moved=moved.append)
    system.defaults = (AIRPODS, SPEAKERS)
    assert audio_streams.refresh()
    assert system.refreshes == 1
    assert system.streams[0].closed
    assert stream._stream.device == AIRPODS
    assert moved == ["AirPods"]


def test_a_new_output_moves_the_voice_without_a_word(system):
    moved = []
    audio_streams.open_input(lambda *a: None, 16000, movable=True,
                             on_moved=moved.append)
    voice = audio_streams.open_output(24000)
    system.defaults = (DESK, ("airpods-out", "AirPods"))
    assert audio_streams.refresh()
    voice.write("block")
    assert voice._stream.device == ("airpods-out", "AirPods")
    assert voice._stream.written == ["block"]
    assert moved == []


def test_a_push_to_talk_recording_is_never_cut_for_a_move(system):
    talking = audio_streams.open_input(lambda *a: None, 16000)
    system.defaults = (AIRPODS, SPEAKERS)
    assert not audio_streams.refresh()
    assert not system.streams[0].closed
    talking.close()
    after = audio_streams.open_input(lambda *a: None, 16000)
    assert system.refreshes == 1 and after._stream.device == AIRPODS


def test_a_write_during_a_move_waits_for_the_new_device(system, monkeypatch):
    voice = audio_streams.open_output(24000)
    old = voice._stream
    system.defaults = (DESK, ("airpods-out", "AirPods"))
    moving, carry_on = threading.Event(), threading.Event()
    real_initialize = sys.modules["sounddevice"]._initialize

    def slow_initialize():
        moving.set()
        carry_on.wait(5)
        real_initialize()

    monkeypatch.setattr(sys.modules["sounddevice"], "_initialize",
                        slow_initialize)
    mover = threading.Thread(target=audio_streams.refresh, daemon=True)
    mover.start()
    assert moving.wait(5)
    writer = threading.Thread(target=voice.write, args=("block",),
                              daemon=True)
    writer.start()
    time.sleep(0.05)
    assert writer.is_alive()
    carry_on.set()
    mover.join(5)
    writer.join(5)
    assert old.written == [] and voice._stream.written == ["block"]


def test_open_streams_move_only_once_the_change_has_settled(system,
                                                          monkeypatch):
    monkeypatch.setattr(audio_streams, "SETTLE_S", 60)
    clock = [100.0]
    monkeypatch.setattr(audio_streams, "time",
                        SimpleNamespace(monotonic=lambda: clock[0]))
    audio_streams.open_input(lambda *a: None, 16000, movable=True)
    system.defaults = (AIRPODS, SPEAKERS)
    assert not audio_streams.refresh()
    clock[0] += 59
    assert not audio_streams.refresh()
    clock[0] += 1
    assert audio_streams.refresh() and system.refreshes == 1


def test_with_nothing_open_a_change_is_read_at_once(system, monkeypatch):
    monkeypatch.setattr(audio_streams, "SETTLE_S", 60)
    audio_streams.open_input(lambda *a: None, 16000).close()
    system.defaults = (AIRPODS, SPEAKERS)
    after = audio_streams.open_input(lambda *a: None, 16000)
    assert after._stream.device == AIRPODS


def test_a_hung_stop_is_abandoned_rather_than_freezing(system, monkeypatch):
    monkeypatch.setattr(audio_streams, "STOP_TIMEOUT_S", 0.05)
    release = threading.Event()
    stuck = audio_streams.open_input(lambda *a: None, 16000, movable=True)
    stuck._stream.abort = lambda: release.wait(5)
    voice = audio_streams.open_output(24000)
    system.defaults = (AIRPODS, SPEAKERS)
    assert not audio_streams.refresh()
    release.set()
    assert system.refreshes == 0
    assert stuck._closed and stuck not in audio_streams._open
    # The others carry on, on the list PortAudio already had.
    assert voice._stream.device == SPEAKERS and not voice._stream.closed
    # And nothing is tried again.
    assert not audio_streams.refresh()


def test_a_restart_that_fails_is_tried_again_at_the_next_check(system):
    moved = []
    stream = audio_streams.open_input(lambda *a: None, 16000, movable=True,
                                      on_moved=moved.append)
    system.defaults = (AIRPODS, SPEAKERS)
    system.restart_fails = 1
    assert not audio_streams.refresh()
    # Even with the defaults back as they were, PortAudio has no list.
    system.defaults = (DESK, SPEAKERS)
    assert audio_streams.refresh()
    assert stream._stream.device == DESK and moved == ["Desk mic"]
    assert not audio_streams.refresh()


def test_the_natural_voice_plays_on_after_a_restart_that_fails(system):
    player = kokoro.Player(lambda: audio_streams.open_output(24000))
    clip = np.zeros((10, 2), dtype="float32")
    try:
        player.play(clip, player.generation)
        assert settle(lambda: not player.busy)
        system.defaults = (DESK, ("airpods-out", "AirPods"))
        system.restart_fails = 1
        # Costs the clip it met.
        player.play(clip, player.generation)
        assert settle(lambda: not player.busy)
        player.play(clip, player.generation)
        assert settle(lambda: not player.busy)
        assert not player.failed
        assert system.streams[-1].device == ("airpods-out", "AirPods")
        assert len(system.streams[-1].written) == 1
    finally:
        player.close()


def test_a_closed_stream_is_not_reopened(system):
    stream = audio_streams.open_input(lambda *a: None, 16000, movable=True)
    stream.close()
    system.defaults = (AIRPODS, SPEAKERS)
    assert audio_streams.refresh()
    assert len(system.streams) == 1


def test_a_stalled_lock_microphone_that_moves_is_not_lost(monkeypatch):
    refreshes = iter([True])
    monkeypatch.setattr(audio_streams, "refresh",
                        lambda: next(refreshes, False))
    monkeypatch.setattr(recorder.OpenMic, "STALLED_S", 0.05)
    lost = []
    mic = recorder.OpenMic(SimpleNamespace(feed=lambda block: []),
                           lambda: None, lambda _s: None, lost.append)
    mic._blocks = __import__("queue").Queue()
    started = time.monotonic()
    mic._run()
    # Lost only at the second stall, the first having moved.
    assert lost == ["The microphone stopped sending sound."]
    assert time.monotonic() - started >= 0.1


@pytest.mark.skipif(sys.platform not in ("win32", "darwin"),
                    reason="no sound devices on this system")
def test_the_system_says_what_its_defaults_are(monkeypatch):
    monkeypatch.undo()
    found = sound_devices.defaults()
    assert len(found) == 2
    for device in found:
        assert device is None or (isinstance(device[0], str)
                                  and isinstance(device[1], str))


@pytest.mark.skipif(sys.platform not in ("win32", "darwin"),
                    reason="no sound devices on this system")
def test_the_system_says_how_the_microphone_is_connected(monkeypatch):
    monkeypatch.undo()
    assert sound_devices.input_is_bluetooth() in (True, False, None)
    assert sound_devices.input_is_wired_headset() in (True, False, None)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows' bus names")
@pytest.mark.parametrize("enumerator, bluetooth", [
    ("BTHENUM", True), ("BTHHFENUM", True), ("BTHLEDEVICE", True),
    ("USB", False), ("HDAUDIO", False), ("ROOT", False)])
def test_a_bluetooth_bus_is_known_by_its_enumerator(enumerator, bluetooth):
    from win.sound_devices import is_bluetooth_bus

    assert is_bluetooth_bus(enumerator) is bluetooth
