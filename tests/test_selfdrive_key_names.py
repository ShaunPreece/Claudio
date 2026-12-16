"""A key Claude names as the keys sent: "+" as the plus key, and a character
with no plain key of its own as the character itself."""

import pytest
import win32con

from selfdrive.channel import ChannelError
from win.selfdrive import native


@pytest.mark.parametrize("key", ["ctrl++", "ctrl+plus"])
def test_ctrl_plus_is_the_plus_key_without_shift(monkeypatch, key):
    # Through VkKeyScan "+" is Shift+=, and Notepad ignores Ctrl+Shift+=.
    monkeypatch.setattr(native.win32api, "VkKeyScan", lambda _char: 0x1BB)
    assert native.parse_key(key) == ([win32con.VK_CONTROL], 0xBB)


@pytest.mark.parametrize("key", ["+", "plus"])
def test_plus_on_its_own_types_a_plus(monkeypatch, key):
    monkeypatch.setattr(native.win32api, "VkKeyScan", lambda _char: 0x1BB)
    assert native.parse_key(key) == ([win32con.VK_SHIFT], 0xBB)


@pytest.mark.parametrize("scan", [0x634, -1], ids=["needs AltGr", "no key"])
def test_a_character_without_a_plain_key_is_sent_as_itself(monkeypatch, scan):
    # On the UK layout the euro sign is AltGr+4, and Notepad types nothing for
    # an injected Ctrl+Alt+4.
    monkeypatch.setattr(native.win32api, "VkKeyScan", lambda _char: scan)
    assert native.NativeChannel._typed_character("€") == "€"


def test_an_ordinary_key_is_not_sent_as_a_character(monkeypatch):
    monkeypatch.setattr(native.win32api, "VkKeyScan", lambda _char: 0x4B)
    assert native.NativeChannel._typed_character("k") is None
    assert native.NativeChannel._typed_character("enter") is None


@pytest.mark.parametrize("named, character", [
    ("ctrl+comma", "ctrl+,"),
    ("ctrl+Full Stop", "ctrl+."),
    ("ctrl+shift+slash", "ctrl+shift+/"),
    ("alt+left bracket", "alt+["),
])
def test_a_punctuation_key_can_be_named(named, character):
    assert native.parse_key(named) == native.parse_key(character)


@pytest.mark.parametrize("key", ["page down", "pgdn", "next"])
def test_page_down_answers_to_its_usual_names(key):
    assert native.parse_key(key) == ([], win32con.VK_NEXT)


def test_an_unknown_key_says_how_to_name_one():
    with pytest.raises(ChannelError, match=r"by its character, such as ctrl\+,"):
        native.parse_key("ctrl+squiggle")


def test_an_altgr_character_cannot_be_part_of_a_chord(monkeypatch):
    monkeypatch.setattr(native.win32api, "VkKeyScan", lambda _char: 0x634)
    with pytest.raises(ChannelError, match="AltGr"):
        native.parse_key("ctrl+€")
