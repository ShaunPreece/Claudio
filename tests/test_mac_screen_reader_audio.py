"""A line is heard whole on a Mac once VoiceOver's own sound has started and
stopped (`mac.screen_reader_audio`), through the tap, or after a fixed pause
where the tap cannot tell."""

import sys

import pytest

from helpers import settle


pytestmark = pytest.mark.skipif(sys.platform != "darwin",
                                reason="VoiceOver's tap")


def _listener(last_sound, tells=True):
    from mac import screen_reader_audio

    heard = screen_reader_audio._Listener(clock=lambda: 0.0)
    heard.last_sound, heard.tells = last_sound, tells
    return heard


def test_quiet_before_the_line_starts_is_not_finished():
    from mac.screen_reader_audio import has_been_spoken

    assert not has_been_spoken(_listener(0.0), said_at=1.0, now=1.3)


def test_sound_then_quiet_is_finished():
    from mac.screen_reader_audio import QUIET_FOR, has_been_spoken

    assert not has_been_spoken(_listener(2.0), said_at=1.0, now=2.0 + QUIET_FOR / 2)
    assert has_been_spoken(_listener(2.0), said_at=1.0, now=2.0 + QUIET_FOR)


def test_a_line_that_never_starts_is_let_go():
    from mac.screen_reader_audio import STARTS_WITHIN, has_been_spoken

    assert has_been_spoken(_listener(0.0), said_at=1.0, now=1.0 + STARTS_WITHIN)


def test_with_no_tap_a_fixed_pause_stands_in():
    from mac.screen_reader_audio import _PAUSE, has_been_spoken

    unheard = _listener(0.0, tells=False)
    assert not has_been_spoken(unheard, said_at=1.0, now=1.0 + _PAUSE / 2)
    assert has_been_spoken(unheard, said_at=1.0, now=1.0 + _PAUSE)


def test_the_listener_follows_the_tap():
    from mac import screen_reader_audio

    answers = iter([None, False, True])
    heard = screen_reader_audio._Listener(sounding=lambda: next(answers, False))
    heard.start()
    assert settle(lambda: heard.tells)
    heard.stop()
