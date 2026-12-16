"""The assistant's speaker with a fake channel, so nothing is heard: held
while the microphone is open."""

import threading
import time

import pytest

from helpers import settle
from voice import kokoro
from voice import speaker as speaker_module


class FakeChannel:
    name = "fake"
    stops_by_poll = False
    takes_volume = False

    def __init__(self):
        self.spoken = []
        self.event = threading.Event()

    def speak(self, text, poll=None):
        self.spoken.append(text)
        self.event.set()

    def silence(self):
        pass

    def close(self):
        pass


@pytest.fixture
def channel(monkeypatch):
    fake = FakeChannel()
    monkeypatch.setattr(speaker_module.channels, "system_voice",
                        lambda *_a, **_k: fake)
    return fake


def _speaker():
    speaker = speaker_module.Speaker(kokoro.WINDOWS_DEFAULT)
    if not settle(lambda: speaker._channel is not None):
        speaker.close()
        pytest.fail("the speaker never found its channel")
    return speaker


def test_nothing_is_said_while_held(channel):
    speaker = _speaker()
    try:
        speaker.hold()
        speaker.say("Still waiting for you.")
        assert not channel.event.wait(0.2)
        speaker.release()
        assert channel.event.wait(2)
        assert channel.spoken == ["Still waiting for you."]
    finally:
        speaker.close()


def test_a_silence_while_held_drops_what_was_waiting(channel):
    speaker = _speaker()
    try:
        speaker.hold()
        speaker.say("Dropped.")
        speaker.silence()
        speaker.release()
        speaker.say("Kept.")
        assert channel.event.wait(2)
        time.sleep(0.1)
        assert channel.spoken == ["Kept."]
    finally:
        speaker.close()


def test_speaking_while_anything_waits_or_plays(channel):
    speaker = _speaker()
    try:
        assert not speaker.speaking
        speaker.hold()
        speaker.say("Waiting.")
        assert speaker.speaking
        speaker.release()
        assert channel.event.wait(2)
        assert settle(lambda: not speaker.speaking)
    finally:
        speaker.close()


def test_say_and_wait_returns_once_the_line_has_been_said(channel):
    speaker = _speaker()
    try:
        assert speaker.say_and_wait("Listening. Headphones please.", timeout=2)
        assert channel.spoken == ["Listening.", "Headphones please."]
    finally:
        speaker.close()


def test_say_and_wait_reports_a_line_silenced_before_its_end(channel):
    speaker = _speaker()
    try:
        speaker.hold()
        result = []
        waiter = threading.Thread(
            target=lambda: result.append(speaker.say_and_wait("Listening.",
                                                              timeout=2)))
        waiter.start()
        assert settle(lambda: speaker.speaking)
        speaker.silence()
        speaker.release()
        waiter.join(3)
        assert result == [False]
    finally:
        speaker.close()


def test_the_screen_reader_is_silenced_as_speech_starts_not_per_sentence(
        channel):
    started = []
    speaker = speaker_module.Speaker(kokoro.WINDOWS_DEFAULT,
                                     before_speaking=lambda: started.append(1))
    try:
        assert settle(lambda: speaker._channel is not None)
        speaker.hold()
        speaker.say("One. Two. Three.")
        speaker.release()
        assert settle(lambda: len(channel.spoken) == 3)
        assert started == [1]
        # Once it has gone quiet, speaking again starts afresh.
        speaker.say("Four.")
        assert settle(lambda: len(channel.spoken) == 4)
        assert started == [1, 1]
    finally:
        speaker.close()
