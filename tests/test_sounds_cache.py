"""Cue files in the app data folder follow the sound they hold, so the
uninstaller's deletion of that folder takes them too."""

import os

import pytest

import sounds


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(sounds.paths, "sounds_dir", lambda: str(tmp_path))
    monkeypatch.setattr(sounds, "_wav_cache", {})
    return tmp_path


def _cue(stem, seconds):
    sounds._wav_cache.clear()
    return sounds._cached_wav(stem, stem, lambda: sounds._silence(seconds))


def test_a_changed_cue_replaces_the_earlier_file(folder):
    first = _cue("cue_test", 0.01)
    second = _cue("cue_test", 0.02)
    assert first and second and first != second
    assert not os.path.exists(first) and os.path.exists(second)
    assert not list(folder.glob("*.part"))


def test_the_same_cue_reuses_its_file(folder):
    first = _cue("cue_test", 0.01)
    assert _cue("cue_test", 0.01) == first


def test_a_cue_whose_name_starts_another_is_left_alone(folder):
    """"cue_voice_start" is a prefix of "cue_voice_start_assistant"."""
    other = _cue("cue_voice_start_assistant", 0.01)
    _cue("cue_voice_start", 0.01)
    _cue("cue_voice_start", 0.02)
    assert os.path.exists(other)


def test_cues_are_cached_in_the_app_data_folder(monkeypatch, tmp_path):
    monkeypatch.setattr(sounds.paths, "app_data_base", lambda: str(tmp_path))
    assert sounds.paths.sounds_dir() == str(tmp_path / "Claudio" / "sounds")


def test_the_clock_is_a_tick_then_a_tock_half_a_second_later():
    import struct

    frames = sounds._thinking_frames("clock", 1.0)
    samples = struct.unpack(f"<{len(frames) // 2}h", frames)
    rate = sounds._FRAMERATE
    assert abs(len(samples) / rate - (0.5 + sounds._CLICK_SECONDS)) < 0.002
    loud = [i for i, s in enumerate(samples) if abs(s) > 1000]
    # Two clicks, the second starting half a second after the first.
    assert loud[0] < rate * 0.005
    assert any(abs(i - rate * 0.5) < rate * 0.005 for i in loud)
    assert max(abs(s) for s in samples) <= sounds._CLOCK_PEAK * 32767 + 1


def test_a_cue_that_cannot_be_written_is_logged_once(folder, monkeypatch):
    logged = []
    monkeypatch.setattr(sounds, "log", logged.append)
    monkeypatch.setattr(sounds, "_wav_failed", set())

    def unwritable():
        raise OSError("access denied")

    assert sounds._cached_wav("cue_x", "cue_x", unwritable) is None
    assert sounds._cached_wav("cue_x", "cue_x", unwritable) is None
    assert len(logged) == 1 and "access denied" in logged[0]
