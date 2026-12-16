"""macOS's speech channels: the system voice's rate and choice of voice,
and when VoiceOver is silenced. Nothing here speaks or posts a key: what
would is replaced."""

import pytest

from mac import speech_channels as mac


class _Voice:
    def __init__(self, name, language):
        self._name, self._language = name, language

    def name(self):
        return self._name

    def language(self):
        return self._language


VOICES = [_Voice("Eddy", "de-DE"), _Voice("Eddy", "en-GB"),
          _Voice("Ava (Premium)", "en-US"), _Voice("Samantha", "en-US")]


def test_a_name_on_several_languages_picks_the_users():
    assert mac._pick_voice(VOICES, "eddy", "en").language() == "en-GB"


def test_a_name_in_no_language_of_the_users_still_picks_one():
    assert mac._pick_voice(VOICES, "Eddy", "fr").language() == "de-DE"


def test_part_of_a_name_finds_the_voice():
    assert mac._pick_voice(VOICES, "Ava", "en").name() == "Ava (Premium)"


def test_no_name_or_no_match_leaves_the_default():
    assert mac._pick_voice(VOICES, None, "en") is None
    assert mac._pick_voice(VOICES, "Nobody", "en") is None


def test_the_rate_spans_half_the_default_to_the_fastest():
    pytest.importorskip("AVFoundation")
    assert mac._speech_rate(0) == pytest.approx(0.5)
    assert mac._speech_rate(None) == pytest.approx(0.5)
    assert mac._speech_rate(10) == pytest.approx(1.0)
    assert mac._speech_rate(-10) == pytest.approx(0.25)
    assert mac._speech_rate(40) == pytest.approx(1.0)
    assert mac._speech_rate(-3) < mac._speech_rate(0) < mac._speech_rate(3)


def test_voiceover_is_never_handed_a_line_from_the_background():
    # The window the line is for gives it (`MainFrame.say_line`).
    assert mac.reader() is None
    assert not mac.READER_TAKES_LINES


def test_voiceover_is_silenced_by_a_key_while_it_is_on(monkeypatch):
    monkeypatch.setattr(mac, "voiceover_on", lambda: True)
    assert isinstance(mac.silencer(), mac.ControlTapSilencer)
    monkeypatch.setattr(mac, "voiceover_on", lambda: False)
    assert mac.silencer() is None


def test_the_system_voice_is_stopped_by_its_poll():
    assert mac.SystemVoice.stops_by_poll
