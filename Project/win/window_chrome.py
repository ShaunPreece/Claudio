"""Windows' window chrome (`ui.window_chrome`)."""

import ctypes
import winreg

import wx

from applog import log


_PERSONALIZE = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"


def system_is_dark():
    """Windows' "Choose your default app mode", read from the registry.

    NOT wx.SystemAppearance: with Windows in dark mode, its IsDark and
    IsSystemDark both answer False, before `use_light_native_controls` and
    after, so "system" would never be dark (confirmed against wxPython
    4.3.1). With no value, as before Windows 10 1809, apps are light."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _PERSONALIZE) as key:
            light, _type = winreg.QueryValueEx(key, "AppsUseLightTheme")
    except OSError:
        return False
    return light == 0


def name_app(app):
    """Nothing on Windows carries wx's name for the app."""


def use_light_native_controls(app):
    """Keep wx itself on the light appearance whatever the saved choice. The
    dark theme is painted onto the real controls instead (ui/dark_mode.py).

    DO NOT HAND wx A DARK APPEARANCE. wx 3.3's dark mode draws checkboxes and
    radio buttons itself, as owner-drawn buttons, and every screen reader
    then meets a push button with no checked state. Must run before the first
    window is created: on MSW, SetAppearance answers CannotChange once one exists."""
    try:
        answer = app.SetAppearance(wx.App.Appearance.Light)
    except Exception as exc:
        log(f"window_chrome: SetAppearance(Light) raised {exc}")
        return
    if answer != wx.App.AppearanceResult.Ok:
        log(f"window_chrome: SetAppearance(Light) answered {answer}")


def apply_dark_titlebar(frame, dark):
    """Ask DWM for a dark or light caption bar. Attribute 20 is documented
    from Windows 10 2004; 19 is its pre-release number. Cosmetic, so failures
    are silent."""
    try:
        hwnd = ctypes.c_void_p(frame.GetHandle())
        value = ctypes.c_int(1 if dark else 0)
        for attribute in (20, 19):
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, attribute, ctypes.byref(value), ctypes.sizeof(value)
            ) == 0:
                return True
    except Exception:
        pass
    return False


# ---- a window behind one of its own dialogs ---------------------------------

_user32 = ctypes.WinDLL("user32")
_user32.IsWindowEnabled.argtypes = [ctypes.c_void_p]
_user32.IsWindowEnabled.restype = ctypes.c_int
_user32.GetLastActivePopup.argtypes = [ctypes.c_void_p]
_user32.GetLastActivePopup.restype = ctypes.c_void_p
_user32.SetForegroundWindow.argtypes = [ctypes.c_void_p]
_user32.SetForegroundWindow.restype = ctypes.c_int


def behind_a_modal(window):
    """Whether one of this window's own dialogs is open over it. Windows
    disables the window a modal belongs to, a message box's as well as a wx
    dialog's, and wx's own IsEnabled does not see the first."""
    return not _user32.IsWindowEnabled(window.GetHandle())


def forward_to_modal(window):
    """Pass the activation of a window behind its own dialog on to the dialog,
    as Alt+Tab does. Windows activates the window behind when it takes the
    foreground after the dialog opened, as on a slow first start, and the
    reader then announces a window whose keyboard is the dialog's."""
    hwnd = window.GetHandle()
    popup = _user32.GetLastActivePopup(hwnd)
    if popup and popup != hwnd:
        _user32.SetForegroundWindow(popup)


def focus_opening_field(field):
    """Nothing: an activating dialog gives its first control focus, and a
    second SetFocus is read twice by NVDA (tests/test_dialog_first_focus.py)."""


def start_chosen(dialog):
    """Always: an activating dialog gives its first control focus."""
    return True


def start_on(control):
    """Nothing: an activating dialog gives its first control focus."""


def show_dialog(dialog):
    dialog.Show()
