"""While the listen lock talks to a window, its state field says so beside
the message box's tint, so colour is never the only sign."""

from types import SimpleNamespace

import pytest


wx = pytest.importorskip("wx")

from ui import main_frame  # noqa: E402
from ui.main_frame import LISTENING_STATUS, MainFrame  # noqa: E402


class Frame:
    _listening = False
    _status_text = ""

    def __init__(self):
        self.fields = []
        self.tinted = []
        self.transcript = SimpleNamespace(set_listening=self.tinted.append)

    def GetStatusBar(self):
        return SimpleNamespace(
            SetStatusText=lambda text, field: self.fields.append(text))

    set_status = MainFrame.set_status
    show_listening = MainFrame.show_listening


def test_the_state_field_follows_the_lock_and_keeps_its_own_text():
    frame = Frame()
    frame.set_status("Ready")
    frame.show_listening(True)
    frame.set_status("Working")
    frame.show_listening(False)
    assert frame.fields == ["Ready", "Ready" + LISTENING_STATUS,
                            "Working" + LISTENING_STATUS, "Working"]
    assert frame.tinted == [True, False]


def test_the_field_is_sized_for_its_longest_text_with_the_lock_on():
    assert main_frame.longest_status_texts()[0].endswith(LISTENING_STATUS)


def test_menu_help_never_writes_the_state_field(app):
    frame = wx.Frame(None)
    try:
        MainFrame._build_status_bar(frame)
        assert frame.GetStatusBarPane() == -1
    finally:
        frame.Destroy()
