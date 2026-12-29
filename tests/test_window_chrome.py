"""Window sizes in `window_chrome`. One read back from settings: missing or
junk falls back to the default, and too small is raised to the minimum. A
dialog's: kept within the screen.
Settings are stubbed, never the user's real settings.json."""

import pytest
import wx

import ui.window_chrome as chrome
from helpers import windows_only
from ui.dark_mode import ThemedDialog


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


@pytest.mark.parametrize("asked, expected", [
    ((300, 200, 400, 300), (300, 200, 400, 300)),
    ((300, 200, 400, 900), (300, 100, 400, 600)),
    ((900, 600, 400, 300), (700, 400, 400, 300)),
    ((0, 0, 400, 300), (100, 100, 400, 300)),
], ids=["fits", "too tall", "off the bottom right", "off the top left"])
def test_a_dialog_opens_within_the_screen(app, no_focus, monkeypatch, asked,
                                          expected):
    monkeypatch.setattr(chrome, "work_area",
                        lambda _window: wx.Rect(100, 100, 1000, 600))
    dialog = ThemedDialog(None)
    try:
        # As the dialogs size themselves, which sets a minimum size too.
        dialog.SetInitialSize(wx.Size(*asked[2:]))
        dialog.SetPosition(wx.Point(*asked[:2]))
        dialog.prepare()
        assert dialog.GetRect().Get() == expected
    finally:
        dialog.Destroy()
        # Deleted at the next idle time, which never comes with no loop.
        wx.GetApp().Yield(True)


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
