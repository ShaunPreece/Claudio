"""The keyboard channel types what it is given, and refuses when it should.

Text is read back from the window itself rather than inferred from a witness:
text can arrive MANGLED while the events going in are correct. THE NEGATIVE
CONTROL is typing into a window that is not in front,
which must be REFUSED: injected keys go wherever focus is.
"""

import time

import pytest
import win32gui

from selfdrive import channel as channels
from win.selfdrive import native


pytestmark = pytest.mark.desktop


@pytest.fixture(scope="module")
def window(open_window):
    return open_window("typing")


@pytest.fixture
def box(window):
    window.focus()
    window.ask("clear")
    return window


def test_focus_lands(window):
    assert window.focus().landed is True
    # Already in front must read as a success, not a failure: treating it as
    # a failure aborts the run.
    assert window.focus().landed is True


@pytest.mark.parametrize("text", [
    "hello",
    "x" * 30,
    "y" * 31,
    "The quick brown fox jumps over the lazy dog.",
    "Lantern under granite kettle thicket vellum.",
    "word " * 60,
    "café naïve £5 ✓",
], ids=["short", "at the paste threshold", "just over it", "a sentence",
        "repeated letters", "long, so pasted", "unicode"])
def test_text_arrives_intact(box, text):
    box.channel.type_text(box.target, text)
    time.sleep(0.4)
    assert box.value() == text


def test_chord_is_sent(box):
    box.channel.type_text(box.target, "replace me")
    box.channel.send_key(box.target, "ctrl+a")
    box.channel.type_text(box.target, "replaced")
    time.sleep(0.4)
    assert box.value() == "replaced"


def test_background_window_is_refused(window):
    taskbar = win32gui.FindWindow("Shell_TrayWnd", None)
    native._force_foreground(taskbar or win32gui.GetDesktopWindow())
    time.sleep(0.6)
    with pytest.raises(channels.ChannelError):
        window.channel.type_text(window.target, "THIS MUST NOT BE TYPED")
    with pytest.raises(channels.ChannelError):
        window.channel.click(window.target, 5, 5)
