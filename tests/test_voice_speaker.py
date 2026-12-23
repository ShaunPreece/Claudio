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


# ---- through the screen reader ----------------------------------------------

class FakeReader:
    """NVDA, which says when it has finished, or with `blocks` False JAWS,
    which does not."""

    def __init__(self, name="NVDA", blocks=True):
        self.name = name
        self.blocks_until_spoken = blocks
        self.cut_off = False
        self.spoken = []
        self.silenced = 0

    def speak(self, text, interrupt=False, poll=None):
        self.spoken.append((text, interrupt))
        return True

    def silence(self):
        self.silenced += 1


class FakeSystemVoice(FakeChannel):
    def available(self):
        return True

    def speak(self, text, interrupt=False, poll=None):
        self.spoken.append(text)
        self.event.set()
        return True


def _reader_channel(monkeypatch, reader, fallback=None, notice=None):
    from voice import screen_reader

    monkeypatch.setattr(screen_reader, "_reader", lambda: reader)
    return screen_reader.ReaderChannel(fallback, notice)


def test_a_reader_that_reports_its_end_is_not_waited_on(monkeypatch):
    reader = FakeReader()
    channel = _reader_channel(monkeypatch, reader)
    started = time.monotonic()
    assert channel.speak("A sentence of several words here.", interrupt=True)
    assert time.monotonic() - started < 0.5
    assert reader.spoken == [("A sentence of several words here.", True)]


def test_a_reader_that_cannot_report_its_end_is_handed_every_sentence_at_once(
        monkeypatch):
    """JAWS queues them itself, so there is no gap between sentences, and
    its own Control clears the whole answer."""
    from voice import screen_reader

    monkeypatch.setattr(screen_reader, "reading_time", lambda _text: 5)
    reader = FakeReader("JAWS", blocks=False)
    stops = []
    channel = _reader_channel(monkeypatch, reader)
    channel._stop_reader = lambda: stops.append(1)
    started = time.monotonic()
    assert channel.speak("One.", interrupt=True)
    assert channel.speak("Two.")
    assert time.monotonic() - started < 0.5
    assert reader.spoken == [("One.", True), ("Two.", False)]
    # Heard for both estimates, summed.
    assert channel.playing
    assert channel._until - started > 9
    channel.silence()
    assert not channel.playing
    assert stops == [1]
    # Nothing left to stop: the reader is not silenced for nothing.
    channel.silence()
    assert stops == [1]


def test_a_sentence_never_interrupts_claudes_own_sentence_still_queued(
        monkeypatch):
    """A reply streamed a few words at a time leaves the speaker's queue
    empty between sentences, so each comes asking to interrupt."""
    from voice import screen_reader

    monkeypatch.setattr(screen_reader, "reading_time", lambda _text: 5)
    reader = FakeReader("JAWS", blocks=False)
    channel = _reader_channel(monkeypatch, reader)
    channel.speak("One.", interrupt=True)
    channel.speak("Two.", interrupt=True)
    assert reader.spoken == [("One.", True), ("Two.", False)]
    # Once it is over, or silenced, the next answer cuts in again.
    channel.silence()
    channel.speak("Three.", interrupt=True)
    assert reader.spoken[-1] == ("Three.", True)


def test_a_reader_that_reports_its_end_leaves_no_estimate(monkeypatch):
    channel = _reader_channel(monkeypatch, FakeReader())
    channel.speak("Done when it returns.")
    assert not channel.playing


def test_say_and_wait_waits_out_a_queued_reader(monkeypatch):
    from voice import screen_reader

    monkeypatch.setattr(screen_reader, "reading_time", lambda _text: 0.6)
    reader = FakeReader("JAWS", blocks=False)
    monkeypatch.setattr(screen_reader, "_reader", lambda: reader)
    monkeypatch.setattr(speaker_module.channels, "system_voice",
                        lambda *_a, **_k: FakeSystemVoice())
    speaker = speaker_module.Speaker(kokoro.SCREEN_READER)
    try:
        assert settle(lambda: speaker._channel is not None)
        started = time.monotonic()
        assert speaker.say_and_wait("Heard. To the end.")
        assert time.monotonic() - started >= 1.1
        assert not speaker.speaking
    finally:
        speaker.close()


def test_silencing_the_speaker_stops_a_reader_that_queued_its_answer(
        monkeypatch):
    from voice import screen_reader

    monkeypatch.setattr(screen_reader, "reading_time", lambda _text: 30)
    reader = FakeReader("JAWS", blocks=False)
    monkeypatch.setattr(screen_reader, "_reader", lambda: reader)
    monkeypatch.setattr(speaker_module.channels, "system_voice",
                        lambda *_a, **_k: FakeSystemVoice())
    stops = []
    speaker = speaker_module.Speaker(kokoro.SCREEN_READER,
                                     before_speaking=lambda: stops.append(1))
    try:
        speaker.say("A long answer.")
        assert settle(lambda: reader.spoken)
        assert speaker.speaking
        speaker.silence()
        assert stops == [1]
        assert not speaker.speaking
    finally:
        speaker.close()


def test_with_no_reader_the_system_voice_answers_after_saying_why(
        monkeypatch):
    fallback = FakeSystemVoice()
    channel = _reader_channel(monkeypatch, None, fallback, "No reader.")
    channel.speak("One.")
    channel.speak("Two.")
    assert fallback.spoken == ["No reader.", "One.", "Two."]


def test_a_silence_from_another_thread_reaches_a_reader_mid_line(
        monkeypatch):
    reader = FakeReader()
    channel = _reader_channel(monkeypatch, reader)
    channel._current = reader
    channel.silence()
    assert reader.silenced == 1
    channel._current = None
    channel.silence()
    assert reader.silenced == 1


def test_through_the_reader_the_first_sentence_interrupts_and_nothing_is_silenced(
        monkeypatch):
    from voice import screen_reader

    reader = FakeReader()
    monkeypatch.setattr(screen_reader, "_reader", lambda: reader)
    monkeypatch.setattr(speaker_module.channels, "system_voice",
                        lambda *_a, **_k: FakeSystemVoice())
    started = []
    speaker = speaker_module.Speaker(kokoro.SCREEN_READER,
                                     before_speaking=lambda: started.append(1))
    try:
        assert speaker._natural is None
        assert settle(lambda: speaker._channel is not None)
        speaker.hold()
        speaker.say("One. Two.")
        speaker.release()
        assert settle(lambda: len(reader.spoken) == 2)
        assert reader.spoken == [("One.", True), ("Two.", False)]
        assert started == []
    finally:
        speaker.close()


def test_a_natural_voice_not_on_disk_is_never_fetched_by_the_speaker(
        channel, monkeypatch):
    monkeypatch.setattr(kokoro, "is_downloaded", lambda: False)
    monkeypatch.setattr(kokoro, "download", lambda **_k: pytest.fail(
        "the speaker downloaded the natural voice"))
    speaker = speaker_module.Speaker(None)
    try:
        # Nothing is said unasked, at sign-in.
        assert not channel.event.wait(0.3)
        speaker.say("Hello.")
        assert settle(lambda: "Hello." in channel.spoken)
        said = " ".join(channel.spoken)
        assert said.index("Download missing voice files") < said.index("Hello.")
        speaker.say("Again.")
        assert settle(lambda: "Again." in channel.spoken)
        assert " ".join(channel.spoken).count("not on this") == 1
    finally:
        speaker.close()


def test_a_voice_downloaded_since_is_not_called_missing(monkeypatch):
    """Saving a natural voice starts the speaker before the download that
    save offers."""
    downloaded = []
    monkeypatch.setattr(kokoro, "is_downloaded", lambda: bool(downloaded))
    monkeypatch.setattr(speaker_module.channels, "system_voice",
                        lambda *_a, **_k: FakeSystemVoice())
    speaker = speaker_module.Speaker(kokoro.setting_for("af_heart"))
    try:
        spoken = []
        monkeypatch.setattr(speaker._natural, "speak",
                            lambda text, **_k: spoken.append(text))
        downloaded.append(True)
        speaker.say("Hello.")
        assert settle(lambda: spoken)
        assert spoken == ["Hello."]
    finally:
        speaker.close()


@pytest.mark.parametrize("answers_with_an_error", [True, False])
def test_a_line_the_user_cuts_off_drops_the_rest_of_the_answer(
        monkeypatch, answers_with_an_error):
    """NVDA's blocking line answers with an error for a cut, or, with some
    synthesisers, as if it had been spoken."""
    from voice import screen_reader

    class CutOff(FakeReader):
        def speak(self, text, interrupt=False, poll=None):
            super().speak(text, interrupt, poll)
            self.cut_off = text == "One."
            return not (self.cut_off and answers_with_an_error)

    reader = CutOff()
    monkeypatch.setattr(screen_reader, "_reader", lambda: reader)
    monkeypatch.setattr(speaker_module.channels, "system_voice",
                        lambda *_a, **_k: FakeSystemVoice())
    speaker = speaker_module.Speaker(kokoro.SCREEN_READER)
    try:
        speaker.hold()
        speaker.say("One. Two. Three.")
        speaker.release()
        assert settle(lambda: not speaker.speaking)
        assert [text for text, _i in reader.spoken] == ["One."]
        # Counted, for `ui.voice_turns` to leave the rest of the reply
        # unsaid.
        assert speaker.cuts == 1
        # The next answer is spoken as normal.
        speaker.say("Four.")
        assert settle(lambda: len(reader.spoken) == 2)
    finally:
        speaker.close()
