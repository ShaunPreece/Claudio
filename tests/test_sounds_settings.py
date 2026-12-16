"""Cue preferences follow the saved settings, so a change made in one Claudio
process reaches the cues every other one plays."""

import pytest

import sounds


class FakeFile:
    """settings.json as the other processes see it."""

    def __init__(self, data):
        self.data = dict(data)
        self.writes = 0
        self.unreadable = False

    def stamp(self):
        return self.writes

    def read(self):
        return None if self.unreadable else dict(self.data)

    def save(self, changes):
        for setting, value in changes.items():
            self.data[setting.key] = value
        self.writes += 1

    def written_elsewhere(self, key, value):
        self.data[key] = value
        self.writes += 1


@pytest.fixture
def saved(monkeypatch):
    # Every preference the module holds, put back afterwards: the suite's
    # silence depends on _enabled staying False.
    for name in ("_store", "_applied_stamp", "_enabled", "_bg_mode",
                 "_thinking_style"):
        monkeypatch.setattr(sounds, name, getattr(sounds, name))
    monkeypatch.setattr(sounds, "_cue_enabled", dict(sounds._cue_enabled))
    file = FakeFile({"sound_cues": False, "background_audio": "half"})
    sounds.follow_saved_settings(file.stamp, file.read, file.save)
    return file


def test_a_change_saved_by_another_process_is_picked_up(saved):
    assert sounds.background_mode() == "half"
    saved.written_elsewhere("background_audio", "silent")
    assert sounds.background_mode() == "silent"


def test_a_setter_saves_and_keeps_what_another_process_wrote(saved):
    saved.written_elsewhere("thinking_style", "drop")
    saved.written_elsewhere("sound_cues", True)
    sounds.set_enabled(False)
    assert saved.data["sound_cues"] is False
    assert sounds.thinking_style() == "drop"


def test_a_cue_missing_from_the_file_is_on(saved):
    saved.written_elsewhere("cue_enabled", {"reply": False})
    assert not sounds.is_cue_enabled("reply")
    saved.written_elsewhere("cue_enabled", {})
    assert sounds.is_cue_enabled("reply")


def test_a_half_written_file_is_read_again_next_time(saved):
    saved.unreadable = True
    saved.written_elsewhere("background_audio", "silent")
    assert sounds.background_mode() == "half"
    saved.unreadable = False
    assert sounds.background_mode() == "silent"


def test_silent_means_nothing_from_behind(saved, monkeypatch):
    monkeypatch.setattr(sounds, "in_foreground", lambda: False)
    saved.written_elsewhere("background_audio", "silent")
    sounds._follow()  # what every play does first
    assert sounds._current_level() is None
    monkeypatch.setattr(sounds, "in_foreground", lambda: True)
    assert sounds._current_level() == "full"


def test_a_process_whose_window_is_not_in_front_is_behind():
    # The suite runs on a hidden desktop, or behind whatever the user has in
    # front: either way the foreground window is not this process's.
    assert sounds.in_foreground() is False
