"""macOS's themes (`ui.dark_mode`): the app's appearance, which every AppKit
control draws itself in, keeping its role and state. Nothing is painted, so
dialogs, frames and menus need nothing of their own."""

import wx


def set_theme(dark):
    app = wx.GetApp()
    if app is not None:
        app.SetAppearance(wx.App.Appearance.Dark if dark
                          else wx.App.Appearance.Light)


def apply(top):
    pass


def theme_frame(frame):
    pass


def theme_live_controls(windows):
    pass


def theme_popup_menus(window):
    pass
