"""The listen lock's lines for VoiceOver are spoken by the window they are
for (`MainFrame.say_line`), as the conversation's own announcement."""

import pytest


wx = pytest.importorskip("wx")

from ui import main_frame  # noqa: E402


class Transcript:
    def __init__(self):
        self.said = []

    def announce(self, text):
        self.said.append(text)


class Frame:
    """Only what `say_line` reads, so a call to anything else fails."""

    def __init__(self):
        self._hwnd = 7
        self.transcript = Transcript()


@pytest.fixture
def frame(monkeypatch):
    monkeypatch.setattr(main_frame.wx, "CallAfter", lambda f, *a: f(*a))
    return Frame()


def test_the_window_in_front_speaks_the_line(frame, monkeypatch):
    monkeypatch.setattr(main_frame.sounds, "in_foreground", lambda: True)
    assert main_frame.MainFrame.say_line(frame, 7, "Talking to Hydra.")
    assert frame.transcript.said == ["Talking to Hydra."]


def test_a_window_behind_says_no(frame, monkeypatch):
    monkeypatch.setattr(main_frame.sounds, "in_foreground", lambda: False)
    assert main_frame.MainFrame.say_line(frame, 7, "Talking to Hydra.") is False
    assert frame.transcript.said == []


def test_another_window_is_not_this_one(frame):
    assert main_frame.MainFrame.say_line(frame, 8, "Talking to Hydra.") is None
