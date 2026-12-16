"""Dark dialogs keep the real controls: darkening App settings must leave every
checkbox, radio button, button, list and drop-down with the style a screen
reader reads its role and state from."""

import sys

import pytest
import wx

from helpers import controls
from ui import dark_mode


if sys.platform != "win32":
    pytest.skip("Windows' painted theme", allow_module_level=True)

from win import dark_mode as win_dark_mode


_BS_OWNERDRAW = 0x0B
_BS_GROUPBOX = 0x07
_LBS_OWNERDRAW = 0x0010 | 0x0020
_CBS_OWNERDRAW = 0x0010 | 0x0020


@pytest.fixture
def settings(build_settings):
    yield build_settings(cue_states=[("reply", "Reply arrives", True)])
    dark_mode.set_theme("light")


def _style(window):
    return win_dark_mode.window_style(window.GetHandle())


def test_dark_settings_keep_every_control_real(settings):
    dark_mode.set_theme("dark")
    dark_mode.apply(settings)
    dark_mode.apply(settings)  # a second call changes nothing
    checked = 0
    for control in controls(settings):
        if isinstance(control, (wx.CheckBox, wx.RadioButton, wx.Button)):
            assert _style(control) & win_dark_mode.BS_TYPEMASK != _BS_OWNERDRAW, control.GetLabel()
            checked += 1
        elif isinstance(control, wx.StaticBox):
            assert _style(control) & win_dark_mode.BS_TYPEMASK == _BS_GROUPBOX, control.GetLabel()
        elif isinstance(control, wx.ListBox):
            assert not _style(control) & _LBS_OWNERDRAW
        elif isinstance(control, wx.Choice):
            assert not _style(control) & _CBS_OWNERDRAW
    assert checked > 10
    assert settings.notebook.GetPage(0).GetBackgroundColour() == wx.Colour(*win_dark_mode.BG)


def test_light_leaves_the_dialog_alone(settings):
    dark_mode.set_theme("light")
    before = settings.notebook.GetPage(0).GetBackgroundColour()
    dark_mode.apply(settings)
    assert settings.notebook.GetPage(0).GetBackgroundColour() == before


def test_every_dialog_takes_the_theme():
    """A dialog built straight on wx.Dialog would stay light in dark mode."""
    import ast

    from helpers import project_sources

    plain = []
    for source in project_sources():
        for node in ast.walk(source.tree):
            if isinstance(node, ast.ClassDef) and any(
                    ast.unparse(base) == "wx.Dialog" for base in node.bases):
                plain.append(f"{source.path.name}: {node.name}")
    assert plain == ["dark_mode.py: ThemedDialog"]


def test_dark_status_bar_keeps_its_text(app):
    """A screen reader's status bar key reads the fields with SB_GETTEXT, which
    an owner-drawn field would answer with no text."""
    import ctypes

    frame = wx.Frame(None)
    frame.SetMenuBar(wx.MenuBar())
    status = frame.CreateStatusBar(2)
    try:
        dark_mode.set_theme("dark")
        dark_mode.theme_frame(frame)
        dark_mode.theme_frame(frame)  # again, as a theme change does
        status.SetStatusText("Ready", 0)
        status.SetStatusText("Opus", 1)
        hwnd = status.GetHandle()
        name = ctypes.create_unicode_buffer(64)
        ctypes.windll.user32.GetClassNameW(hwnd, name, 64)
        assert name.value == "msctls_statusbar32"
        # A private instance: argtypes set on the shared ctypes.windll.user32
        # would stay on it for every later caller in the run.
        send = ctypes.WinDLL("user32").SendMessageW
        send.argtypes = (ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_void_p)
        send.restype = ctypes.c_ssize_t
        buffer = ctypes.create_unicode_buffer(64)
        result = send(hwnd, 0x40D, 1, ctypes.addressof(buffer))  # SB_GETTEXTW
        assert buffer.value == "Opus"
        assert not result >> 16 & 0x1000  # SBT_OWNERDRAW
        frame.Update()
    finally:
        dark_mode.set_theme("light")
        frame.Destroy()
        wx.GetApp().Yield(True)
