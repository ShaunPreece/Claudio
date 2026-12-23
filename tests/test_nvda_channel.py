"""Whether a line spoken through NVDA was cut off, which NVDA's own answer
does not reliably say (`win.selfdrive.speech.NvdaChannel`)."""

import sys

import pytest


if sys.platform != "win32":
    pytest.skip("NVDA runs on Windows", allow_module_level=True)

from win.selfdrive import speech


STILL = (5, 5)


class FakeClient:
    """NVDA's controller client. `reaches`: speech gets as far as the mark."""

    def __init__(self, reaches=True, result=0):
        self.reaches = reaches
        self.result = result
        self.ssml = None

    def nvdaController_speakSsml(self, ssml, *_args):
        self.ssml = ssml
        if self.reaches and "<mark" in ssml:
            speech._mark_reached("last")
        return self.result


def _channel(client):
    channel = speech.NvdaChannel()
    channel._dll = client
    return channel


@pytest.fixture(autouse=True)
def no_key(monkeypatch):
    monkeypatch.setattr(speech, "_key_since", lambda _moment: False)


def test_a_line_heard_to_its_last_word_was_not_cut_off():
    channel = _channel(FakeClient())
    assert channel.speak("Heard to the end.")
    assert not channel.cut_off


def test_a_cut_nvda_reports_as_spoken_is_still_a_cut():
    channel = _channel(FakeClient(reaches=False))
    # Still True: a drive takes False for a channel that has failed.
    assert channel.speak("Cut off in the middle.")
    assert channel.cut_off


def test_a_cut_nvda_reports_is_a_cut():
    channel = _channel(FakeClient(result=speech.NvdaChannel.ERROR_CANCELLED))
    assert not channel.speak("Cut off in the middle.")
    assert channel.cut_off


def test_a_key_in_the_last_word_is_a_cut(monkeypatch):
    monkeypatch.setattr(speech, "_key_since", lambda _moment: True)
    channel = _channel(FakeClient())
    channel.speak("Cut off at the end.")
    assert channel.cut_off


def test_a_cut_line_does_not_mark_the_next_one():
    client = FakeClient(reaches=False)
    channel = _channel(client)
    channel.speak("Cut off in the middle.")
    client.reaches = True
    channel.speak("Heard to the end.")
    assert not channel.cut_off


def test_a_line_of_one_word_is_not_taken_for_a_cut():
    client = FakeClient(reaches=False)
    channel = _channel(client)
    channel.speak("Done.")
    assert not channel.cut_off
    assert "<mark" not in client.ssml


@pytest.mark.parametrize("text, ssml", [
    ("Save & Close it.",
     '<speak>Save &amp; Close <mark name="last"/>it.</speak>'),
    # Punctuation on its own is not a word: nothing may be said for it, and
    # the mark would be at the end.
    ("He said yes -", '<speak>He said <mark name="last"/>yes -</speak>'),
    ("Two words \n", '<speak>Two <mark name="last"/>words \n</speak>'),
    ("  Done.", "<speak>  Done.</speak>"),
    ("- -", "<speak>- -</speak>"),
])
def test_the_mark_goes_ahead_of_the_last_word(text, ssml):
    assert speech._marked(text)[0] == ssml


@pytest.mark.parametrize("last_input, pointer, pressed", [
    (1001, STILL, True),
    (1000, STILL, False),
    (999, STILL, False),
    (1001, (6, 5), False),      # the mouse
])
def test_only_a_key_after_the_moment_counts(monkeypatch, last_input, pointer,
                                            pressed):
    monkeypatch.undo()

    def get_last_input(ref):
        ref._obj[1] = last_input
        return 1

    class User32:
        GetLastInputInfo = staticmethod(get_last_input)

    class Windll:
        user32 = User32

    monkeypatch.setattr(speech.ctypes, "windll", Windll)
    monkeypatch.setattr(speech, "_pointer", lambda: pointer)
    assert speech._key_since((1000, STILL)) is pressed
