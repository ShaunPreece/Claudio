"""The listen lock's screen reader: barge-in never waits on NVDA, is not held
up by a line the reader is still speaking, and a line given up on is never
spoken late."""

import threading
from types import SimpleNamespace

import pytest

from helpers import settle
from voice import channels, screen_reader


class Nvda:
    name = "NVDA"

    def __init__(self, running=True):
        self.running = running
        self.silenced = 0
        # Set to hold `silence` until released, as an NVDA that hangs would.
        self.hold = None
        self.entered = threading.Event()

    def available(self):
        return self.running

    def silence(self):
        self.entered.set()
        if self.hold is not None:
            self.hold.wait(5)
        self.silenced += 1


class BlockingReader:
    """A reader whose `speak` returns only once released, as NVDA 2024.1
    or newer does once the line is spoken."""

    blocks_until_spoken = True

    def __init__(self):
        self.speaking = threading.Event()
        self.release = threading.Event()
        self.said = []

    def speak(self, text):
        self.said.append(text)
        self.speaking.set()
        self.release.wait(5)


@pytest.fixture
def silencers(monkeypatch):
    asked = []
    monkeypatch.setattr(channels, "silencer",
                        lambda excluding=None: asked.append(excluding))
    return asked


@pytest.fixture
def reader():
    built = screen_reader.ScreenReader()
    yield built
    built.close()


def test_nvda_is_silenced_while_it_is_still_speaking_a_line(
        reader, monkeypatch, silencers):
    speaking = BlockingReader()
    monkeypatch.setattr(screen_reader, "_reader", lambda: speaking)
    nvda = reader._alone = Nvda()
    threading.Thread(target=reader.say, args=("No open project.", True),
                     daemon=True).start()
    assert speaking.speaking.wait(5)
    reader.silence()
    assert settle(lambda: nvda.silenced == 1)
    speaking.release.set()
    # The queued silence is for any other reader, never NVDA again.
    assert settle(lambda: silencers == ["NVDA"])


def test_an_nvda_that_hangs_does_not_hold_up_the_caller(reader, silencers):
    nvda = reader._alone = Nvda()
    nvda.hold = threading.Event()
    returned = threading.Event()

    def barge_in():
        reader.silence()
        assert nvda.entered.wait(5)
        reader.silence()
        reader.silence()
        returned.set()

    threading.Thread(target=barge_in, daemon=True).start()
    assert returned.wait(5)
    nvda.hold.set()
    # Asked for while one was in progress, the rest become one more.
    assert settle(lambda: nvda.silenced == 2)
    assert settle(lambda: silencers == ["NVDA"] * 3)


def test_without_nvda_running_only_the_reader_thread_silences(
        reader, silencers):
    nvda = reader._alone = Nvda(running=False)
    reader.silence()
    assert settle(lambda: silencers == ["NVDA"])
    assert nvda.silenced == 0


def test_a_line_given_up_on_is_not_spoken_later(reader, monkeypatch):
    first, second = BlockingReader(), BlockingReader()
    readers = iter([first, second])
    monkeypatch.setattr(screen_reader, "_reader", lambda: next(readers))
    monkeypatch.setattr(screen_reader, "_TAKEN_S", 0.05)
    threading.Thread(target=reader.say, args=("First.", True),
                     daemon=True).start()
    assert first.speaking.wait(5)
    assert reader.say("Second.") is False
    first.release.set()
    done = threading.Event()
    # Patched before posting: a reader thread taking "Third." first would
    # get `second` from `readers` and block on it.
    monkeypatch.setattr(screen_reader, "_reader", lambda: None)
    reader.speak("Third.", fallback=lambda _text: done.set())
    assert done.wait(5)
    assert second.said == []


def test_say_and_wait_for_a_reader_that_cannot_report_waits_off_its_thread(
        reader, monkeypatch, silencers):
    class Jaws:
        blocks_until_spoken = False

        def speak(self, _text):
            pass

    estimates = []

    class HeldTimers:
        """`threading` for the module, with each estimate's timer held until
        the test fires it, so a slow PC cannot end the estimate early."""

        def __getattr__(self, name):
            return getattr(threading, name)

        @staticmethod
        def Timer(interval, function):
            estimates.append((interval, function))
            return SimpleNamespace(daemon=False, start=lambda: None)

    monkeypatch.setattr(screen_reader, "_reader", lambda: Jaws())
    monkeypatch.setattr(screen_reader, "_WORDS_PER_S", 10)
    monkeypatch.setattr(screen_reader, "threading", HeldTimers())
    reader._alone = Nvda(running=False)
    finished = threading.Event()

    def say():
        reader.say("one two three four five", wait=True)
        finished.set()

    threading.Thread(target=say, daemon=True).start()
    reader.silence()
    assert settle(lambda: silencers == ["NVDA"])
    assert settle(lambda: estimates)
    assert not finished.is_set()
    [(seconds, spoken)] = estimates
    assert seconds == 0.5
    spoken()
    assert finished.wait(5)
