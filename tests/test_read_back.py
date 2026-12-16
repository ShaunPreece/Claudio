"""Hearing Claude's replies again by voice: "repeat", "previous message" and
"next message", from a reading position that starts at the latest reply."""

import pytest


wx = pytest.importorskip("wx")

from ui import main_frame  # noqa: E402
from voice import commands  # noqa: E402


def test_the_phrases_are_whole_commands():
    assert commands.read_back("Repeat.") == commands.REPEAT
    assert commands.read_back("Okay, say that again.") == commands.REPEAT
    assert commands.read_back("Most recent message.") == commands.REPEAT
    assert commands.read_back("Repeat last message.") == commands.REPEAT
    assert commands.read_back("Previous message.") == commands.PREVIOUS
    assert commands.read_back("Previous passage.") == commands.PREVIOUS
    assert commands.read_back("Next message.") == commands.NEXT
    assert commands.read_back("repeat the test suite") is None
    assert commands.read_back("go back to Hydra") is None


class Transcript:
    def __init__(self, replies):
        self._replies = replies
        self.read = []

    def replies(self):
        return self._replies

    def hush(self):
        pass

    def announce_reply(self, text):
        self.read.append(text)


class Frame:
    def __init__(self, replies):
        self.transcript = Transcript(replies)
        self.voice = None
        self._reading_at = None

    def _read_aloud(self, text):
        main_frame.MainFrame._read_aloud(self, text)


def read(frame, which):
    main_frame.MainFrame.read_back(frame, which)
    return frame.transcript.read[-1]


def test_previous_and_next_walk_the_replies_from_the_latest():
    frame = Frame(["First.", "Second.", "Third."])
    assert read(frame, commands.REPEAT) == "Third."
    assert read(frame, commands.PREVIOUS) == "Second."
    assert read(frame, commands.PREVIOUS) == "First."
    assert read(frame, commands.PREVIOUS) == "No earlier replies."
    assert read(frame, commands.REPEAT) == "First."
    assert read(frame, commands.NEXT) == "Second."
    assert read(frame, commands.NEXT) == "Third."
    assert read(frame, commands.NEXT) == "That is the latest reply."


def test_with_no_replies_it_says_so():
    assert read(Frame([]), commands.REPEAT) == "There are no replies yet."
