"""What is played as the microphone opens waits out the silence of a headset
switching to its microphone."""

import threading

import pytest

import sound_devices
from helpers import settle
from voice import headset


def connected(monkeypatch, bluetooth, wired):
    monkeypatch.setattr(sound_devices, "input_is_bluetooth", lambda: bluetooth)
    monkeypatch.setattr(sound_devices, "input_is_wired_headset", lambda: wired)


@pytest.fixture
def cues(monkeypatch):
    played = []
    monkeypatch.setattr(headset.sounds, "play_full", played.append)
    monkeypatch.setattr(headset, "WIRED_GAP_S", 0.05)
    return played


@pytest.mark.parametrize("bluetooth, wired, wait", [
    (True, False, headset.BLUETOOTH_GAP_S),
    (None, None, headset.BLUETOOTH_GAP_S),
    (False, None, 0.0),
    (False, False, 0.0),
    (False, True, headset.WIRED_GAP_S)])
def test_a_line_waits_for_as_long_as_the_headset_is_silent(
        monkeypatch, bluetooth, wired, wait):
    connected(monkeypatch, bluetooth, wired)
    assert headset.line_wait() == wait


def test_a_system_that_cannot_say_is_unknown(monkeypatch):
    def fails():
        raise OSError("no sound")

    monkeypatch.setattr(sound_devices, "input_is_bluetooth", fails)
    monkeypatch.setattr(sound_devices, "input_is_wired_headset", fails)
    assert headset.line_wait() == headset.BLUETOOTH_GAP_S


@pytest.mark.parametrize("wired", [False, None])
def test_the_start_cue_is_at_once_without_a_wired_headset(
        monkeypatch, cues, wired):
    connected(monkeypatch, False, wired)
    headset.play_start_cue("voice_start", lambda: False)
    assert cues == ["voice_start"]


def test_the_start_cue_waits_for_a_wired_headset(monkeypatch, cues):
    connected(monkeypatch, False, True)
    headset.play_start_cue("voice_start", lambda: True)
    assert cues == []
    assert settle(lambda: cues == ["voice_start"])


def test_a_microphone_closed_meanwhile_gets_no_start_cue(monkeypatch, cues):
    connected(monkeypatch, False, True)
    asked = threading.Event()

    def still_open():
        asked.set()
        return False

    headset.play_start_cue("voice_start", still_open)
    assert asked.wait(5)
    # A negative check: nothing plays, in this time.
    assert not settle(lambda: cues, 0.1)
