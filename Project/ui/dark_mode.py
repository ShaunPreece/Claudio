"""The app's light and dark themes, on the platform's own controls, so every
control keeps the role and state a screen reader takes from it.

`set_theme` takes "light" or "dark", as resolved by
window_chrome.resolve_theme. Popup menus change at once; each dialog takes it
as it is shown (`ThemedDialog`), so a change reaches the next dialog opened.
A frame's menu bar and status bar follow `theme_frame`, called once both
exist and again after `set_theme`. `theme_live_controls` brings controls that
stay open across a change, such as the main window's, to the current theme,
either way. `theme_popup_menus(window)` keeps the menus a window opens in the
theme: a frame has it from theme_frame, and anything else that opens a menu,
such as the tray icon's hidden window, needs it once.

The platform supplies `set_theme(dark)`, `apply(top)` (theme a dialog or
frame and every control in it, once every control exists and before it is
shown; harmless to repeat), `theme_frame(frame)`,
`theme_live_controls(windows)` and `theme_popup_menus(window)`.
"""

import sys

import wx

from ui import control_names


if sys.platform == "win32":
    from win.dark_mode import apply, theme_frame, theme_live_controls, theme_popup_menus
    from win.dark_mode import set_theme as _set_theme
elif sys.platform == "darwin":
    from mac.dark_mode import apply, theme_frame, theme_live_controls, theme_popup_menus  # noqa: F401 - re-exported
    from mac.dark_mode import set_theme as _set_theme
else:
    raise ImportError(f"No themes for {sys.platform}: the Windows ones are "
                      "win/dark_mode.py")


_dark = False


def set_theme(theme):
    global _dark
    _dark = theme == "dark"
    _set_theme(_dark)


def is_dark():
    return _dark


class ThemedDialog(wx.Dialog):
    """A wx.Dialog that takes the theme, names its fields after their labels
    (`control_names`) and is kept within the screen, as it is shown, by which
    time every control has been built and its size and place are set.

    A checkbox goes on a wx.Panel, never straight on the dialog: wx 3.3.3
    asserts when a dialog holding a checkbox directly is destroyed. Text to be
    read as the dialog opens goes straight on the dialog
    (`ui.paragraphs.add_paragraphs`)."""

    def prepare(self):
        """Theme, names, a size the screen has room for and the control it
        opens on, for a caller that puts the window on screen before `Show`
        (`window_chrome.show_dialog`).
        Safe to repeat."""
        from ui import window_chrome

        apply(self)
        control_names.name_from_labels(self)
        window_chrome.fit_on_screen(self)
        window_chrome.open_on_first_control(self)

    def Show(self, show=True):
        if show:
            self.prepare()
        return super().Show(show)

    def ShowModal(self):
        self.prepare()
        return super().ShowModal()
