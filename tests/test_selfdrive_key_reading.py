"""How a key Claude names is read on every system (`selfdrive.keys.read`),
before each system looks up its own key codes."""

import pytest

from selfdrive import keys
from selfdrive.channel import ChannelError


MODIFIERS = {"ctrl": 1, "control": 1, "shift": 2, "alt": 3}


@pytest.mark.parametrize("key, expected", [
    ("ctrl+shift+s", ([1, 2], "s")),
    ("Shift + Tab", ([2], "tab")),
    ("page_down", ([], "pagedown")),
    ("page down", ([], "pagedown")),
    ("ctrl+comma", ([1], ",")),
    ("ctrl+left bracket", ([1], "[")),
    ("ctrl++", ([1], "+")),
    ("ctrl+plus", ([1], "+")),
    ("+", ([], "+")),
    ("alt+shift", ([3], "shift")),
])
def test_a_key_is_split_into_modifiers_and_its_name(key, expected):
    assert keys.read(key, MODIFIERS) == expected


def test_a_modifier_named_twice_is_held_once():
    assert keys.read("ctrl+control+s", MODIFIERS) == ([1], "s")


@pytest.mark.parametrize("key, message", [
    ("", "No key was named"),
    ("hyper+s", "hyper is not a modifier key"),
])
def test_what_cannot_be_read_is_refused(key, message):
    with pytest.raises(ChannelError, match=message):
        keys.read(key, MODIFIERS)
