"""Saving a maximised window's state, in `window_chrome`.

A maximised frame's GetSize() is the maximised size, so saving it would make
the window full screen for good and never restore down. Settings are stubbed,
never the user's real settings.json. Reading the size back is checked in
tests/test_window_chrome.py, which opens no window.
"""

import pytest
import wx

import ui.window_chrome as chrome


pytestmark = pytest.mark.desktop


def test_maximised_window_leaves_the_restore_size_alone(app, saved_settings):
    saved_settings["window_size"] = [1000, 800]
    frame = wx.Frame(None, title="window state test", size=(1000, 800))
    frame.Maximize()
    frame.Show()
    wx.Yield()
    try:
        assert frame.IsMaximized()
        chrome.save_window_state(frame)
        assert saved_settings["window_maximised"] is True
        assert saved_settings["window_size"] == [1000, 800]

        frame.Restore()
        wx.Yield()
        chrome.save_window_state(frame)
        assert saved_settings["window_maximised"] is False
        # Stored in DIPs, so checked as a round trip rather than a literal.
        stored = frame.FromDIP(wx.Size(*saved_settings["window_size"]))
        actual = frame.GetSize()
        assert abs(stored.width - actual.width) <= 2
        assert abs(stored.height - actual.height) <= 2
    finally:
        frame.Destroy()
        wx.Yield()
