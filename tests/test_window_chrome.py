"""The window size read back from settings, in `window_chrome`: missing or
junk falls back to the default, and too small is raised to the minimum.
Settings are stubbed, never the user's real settings.json."""

import pytest

import ui.window_chrome as chrome
from helpers import windows_only


@pytest.mark.parametrize("stored, expected", [
    (None, chrome.DEFAULT_FRAME_SIZE_DIP),
    (["wide", None], chrome.DEFAULT_FRAME_SIZE_DIP),
    ([40, 40], chrome.MIN_FRAME_SIZE_DIP),
    ([1000, 800], (1000, 800)),
], ids=["missing", "junk", "too small", "sane"])
def test_saved_size(saved_settings, stored, expected):
    if stored is not None:
        saved_settings["window_size"] = stored
    assert chrome.saved_frame_size_dip() == expected


@pytest.mark.parametrize("system_dark, expected", [
    (True, "dark"), (False, "light")])
def test_system_follows_the_systems_own_setting(monkeypatch, system_dark,
                                                 expected):
    # wx's answer cannot be used: on Windows it says light whatever Windows
    # is set to.
    monkeypatch.setattr(chrome, "system_is_dark", lambda: system_dark)
    assert chrome.resolve_theme("system") == expected
    assert chrome.resolve_theme("nonsense") == expected


def test_a_chosen_theme_ignores_the_system(monkeypatch):
    monkeypatch.setattr(chrome, "system_is_dark", lambda: True)
    assert chrome.resolve_theme("light") == "light"


@windows_only
@pytest.mark.parametrize("stored, expected", [
    (0, True), (1, False), (None, False)], ids=["dark", "light", "unset"])
def test_windows_app_mode_is_read_from_the_registry(monkeypatch, stored,
                                                     expected):
    from win import window_chrome as win_chrome

    class Key:
        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

    def query(_key, name):
        assert name == "AppsUseLightTheme"
        if stored is None:
            raise FileNotFoundError
        return stored, 4

    monkeypatch.setattr(win_chrome.winreg, "OpenKey", lambda *_a: Key())
    monkeypatch.setattr(win_chrome.winreg, "QueryValueEx", query)
    assert win_chrome.system_is_dark() is expected
