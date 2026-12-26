"""The status bar's state field. While the listen lock talks to a window, it
says so beside the message box's tint, so colour is never the only sign; and
the field is sized from its widest text, so nothing written there is cut off."""

import ast
from pathlib import Path
from types import SimpleNamespace

import pytest

from helpers import PROJECT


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


def _state_texts():
    """Every string literal passed to a `set_status` call in the app."""
    found = {}
    for path in Path(PROJECT).rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "set_status"):
                for arg in node.args:
                    for part in ast.walk(arg):
                        if (isinstance(part, ast.Constant)
                                and isinstance(part.value, str)):
                            found[part.value] = path.name
    return found


def test_no_state_text_is_wider_than_the_one_the_field_is_sized_from(app):
    frame = wx.Frame(None)
    try:
        bar = frame.CreateStatusBar()
        dc = wx.ClientDC(bar)
        dc.SetFont(bar.GetFont())
        limit = dc.GetTextExtent(main_frame.WIDEST_STATE).width
        texts = _state_texts()
        assert "Ready" in texts
        wider = [f"{text!r} in {where}" for text, where in texts.items()
                 if dc.GetTextExtent(text).width > limit]
        assert wider == []
    finally:
        frame.Destroy()


def test_menu_help_never_writes_the_state_field(app):
    frame = wx.Frame(None)
    try:
        MainFrame._build_status_bar(frame)
        assert frame.GetStatusBarPane() == -1
    finally:
        frame.Destroy()
