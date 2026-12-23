"""`mac/voiceover_tap.sounding` over a made-up tap: nothing here taps
VoiceOver."""

from types import SimpleNamespace

import pytest


pytest.importorskip("CoreAudio")

import settings  # noqa: E402
from mac import voiceover_tap  # noqa: E402


class FakeTap:
    made = []

    def __init__(self, pid):
        self.pid = pid
        self.last_sound = 0.0
        self.carried_sound = False
        self.closed = False
        FakeTap.made.append(self)

    def close(self):
        self.closed = True


@pytest.fixture
def tap(monkeypatch, saved_settings):
    saved_settings[settings.READER_AUDIO_ALLOWED] = True
    monkeypatch.setattr(voiceover_tap, "_allowed", False)
    monkeypatch.setattr(voiceover_tap, "_allowed_read_at", None)
    FakeTap.made = []
    monkeypatch.setattr(voiceover_tap, "_Tap", FakeTap)
    monkeypatch.setattr(voiceover_tap, "_tap", None)
    monkeypatch.setattr(voiceover_tap, "_failed_pid", None)
    monkeypatch.setattr(voiceover_tap, "_watch_idle", lambda: None)
    monkeypatch.setattr(voiceover_tap, "_close_at_exit", lambda: None)
    monkeypatch.setattr(voiceover_tap.vo, "voiceover_pid", lambda: 42)
    clock = [100.0]
    monkeypatch.setattr(voiceover_tap, "time",
                        SimpleNamespace(monotonic=lambda: clock[0]))
    return clock


def test_no_tap_is_made_until_the_user_agrees(tap, saved_settings):
    # Making one raises macOS's prompt, which Claudio explains first.
    saved_settings[settings.READER_AUDIO_ALLOWED] = False
    assert voiceover_tap.sounding() is None and FakeTap.made == []
    saved_settings[settings.READER_AUDIO_ALLOWED] = True
    tap[0] += voiceover_tap._ALLOWED_RECHECK_S
    voiceover_tap.sounding()
    assert len(FakeTap.made) == 1


def test_a_tap_that_has_carried_no_sound_cannot_tell(tap):
    # A tap macOS has not allowed records zeros, the same as silence.
    assert voiceover_tap.sounding() is None


def test_sound_counts_until_the_hold_runs_out(tap):
    voiceover_tap.sounding()
    made = FakeTap.made[0]
    made.carried_sound, made.last_sound = True, 100.0
    assert voiceover_tap.sounding() is True
    tap[0] = 100.0 + voiceover_tap._HOLD_S + 0.01
    assert voiceover_tap.sounding() is False


def test_a_new_voiceover_gets_a_new_tap(tap, monkeypatch):
    voiceover_tap.sounding()
    monkeypatch.setattr(voiceover_tap.vo, "voiceover_pid", lambda: 43)
    voiceover_tap.sounding()
    assert FakeTap.made[0].closed and FakeTap.made[1].pid == 43


def test_a_tap_that_cannot_be_made_is_not_tried_again(tap, monkeypatch):
    tries = []

    def refuse(pid):
        tries.append(pid)
        raise RuntimeError("no")

    monkeypatch.setattr(voiceover_tap, "_Tap", refuse)
    assert voiceover_tap.sounding() is None
    assert voiceover_tap.sounding() is None
    assert tries == [42]


def test_a_voiceover_that_has_made_no_sound_yet_is_tried_again(tap,
                                                               monkeypatch):
    listed = []

    def make(pid):
        if not listed:
            raise voiceover_tap._NotListed
        return FakeTap(pid)

    monkeypatch.setattr(voiceover_tap, "_Tap", make)
    assert voiceover_tap.sounding() is None and FakeTap.made == []
    listed.append(True)
    voiceover_tap.sounding()
    assert len(FakeTap.made) == 1


def test_where_the_tap_cannot_tell_the_fallback_answers(tap):
    assert voiceover_tap.sounding_or(lambda: True) is True


def test_where_the_tap_can_tell_it_answers_over_the_fallback(tap):
    voiceover_tap.sounding()
    made = FakeTap.made[0]
    made.carried_sound, made.last_sound = True, 0.0
    # Silent on the tap, though the output state would say it is running.
    assert voiceover_tap.sounding_or(lambda: True) is False
