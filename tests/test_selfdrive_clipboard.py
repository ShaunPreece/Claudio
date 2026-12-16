"""Borrowing the clipboard for a paste puts the user's own contents back, and
says so when it cannot."""

import pytest

from selfdrive.channel import ChannelError
from win.selfdrive import native


class _UserClipboard:
    """user32's clipboard calls over a clipboard holding text and an image."""

    FORMATS = (1, 8)

    def OpenClipboard(self, _hwnd):
        return True

    def CloseClipboard(self):
        return True

    def EmptyClipboard(self):
        return True

    def EnumClipboardFormats(self, fmt):
        at = self.FORMATS.index(fmt) + 1 if fmt else 0
        return self.FORMATS[at] if at < len(self.FORMATS) else 0

    def GetClipboardData(self, fmt):
        return fmt

    def RegisterClipboardFormatW(self, _name):
        return 0xC000


def test_a_paste_the_clipboard_refuses_puts_the_users_back(monkeypatch):
    clipboard = native.clipboard
    put = []

    def refuse_text(fmt, data):
        put.append((fmt, data))
        return fmt != clipboard.CF_UNICODETEXT

    monkeypatch.setattr(clipboard, "_user32", _UserClipboard())
    monkeypatch.setattr(clipboard, "_read_handle", lambda fmt: f"{fmt}".encode())
    monkeypatch.setattr(clipboard, "_put", refuse_text)
    with pytest.raises(ChannelError), clipboard.Borrowed("secret"):
        pass
    assert (1, b"1") in put
    assert (8, b"8") in put


def test_a_clipboard_held_on_the_way_out_is_reported_not_restored(
        monkeypatch):
    clipboard = native.clipboard
    user32 = _UserClipboard()
    opens = iter([True])
    user32.OpenClipboard = lambda _hwnd: next(opens, False)
    monkeypatch.setattr(clipboard, "_user32", user32)
    monkeypatch.setattr(clipboard, "_read_handle", lambda fmt: f"{fmt}".encode())
    monkeypatch.setattr(clipboard, "_put", lambda _fmt, _data: True)
    monkeypatch.setattr(clipboard, "_OPEN_PAUSE", 0)
    monkeypatch.setattr(clipboard, "_READERS_DONE_WITHIN", 0)
    with clipboard.Borrowed("secret") as borrowed:
        pass
    assert borrowed.restored is False
