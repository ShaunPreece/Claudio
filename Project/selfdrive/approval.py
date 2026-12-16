"""Which steps a supervised drive puts to the user, and which it only announces.

Pure functions of a step's key, description and focused control, so the rules
can be checked without a running session.
"""

import re

from . import keys, system
from .channel import ChannelError


# Names that give the user nothing to approve or refuse. A click or drag whose
# control cannot be named is refused in code rather than announced as a
# coordinate.
_NAMELESS = {"", "it", "there", "that", "this", "here", "the button", "button",
             "the control", "control", "element", "link", "the link"}


def is_nameless(name):
    """Whether a name gives the user nothing to approve or refuse. Shared by
    click and drag: a drag has two of these, and naming one end is half a
    warning."""
    name = (name or "").strip()
    return (name.lower().rstrip(".") in _NAMELESS
            or name.replace(",", "").replace(" ", "").isdigit())


# Keys that only MOVE, and so are announced without being put to the user:
# Tab, alone or with Shift. ARROWS ARE NOT FREE AND MUST NEVER BE: on a combo
# box, a slider, a spin control or a radio group an arrow CHANGES THE VALUE.
_NAVIGATION_KEY = keys.TAB
_NAVIGATION_MODIFIERS = ([], [keys.SHIFT])

# Keys that move the caret in text but change the value everywhere else: End
# on a slider sets it to maximum, Page Down in a list selects another option.
# Free only with no modifier, and when the focused control is one of
# `_CARET_ROLES`.
_CARET_KEYS = frozenset((
    keys.HOME, keys.END, keys.PAGE_UP, keys.PAGE_DOWN,
))
_CARET_ROLES = frozenset(("edit", "document"))

# Words that mean an action cannot be taken back, so a supervised run puts it
# to the user even though it asks about nothing else. A SAFETY NET, NOT THE
# MECHANISM: it matches wording Claude chose, so the system prompt asks for the
# confirmation separately.
#
# "Cancel" and "format" are left out on purpose: Cancel is the safe answer in
# nearly every dialog, and "format" is mostly about text.
_IRREVERSIBLE = (
    "buy", "purchase", "order", "pay", "payment", "checkout", "subscribe",
    "unsubscribe", "send", "submit", "post", "publish", "share", "upload",
    "sell", "delete", "remove", "erase", "trash", "discard", "wipe", "empty",
    "reset", "uninstall", "overwrite", "replace", "confirm", "transfer",
    "donate",
)
# The forms `_forms` cannot build.
_IRREGULAR = ("sent", "paid", "bought", "sold", "overwrote", "overwritten")


def _forms(word):
    """A word and its regular inflections: "delete" gives "deletes",
    "deleted" and "deleting". A form that is not a real word costs nothing,
    since it never appears in a description."""
    forms = {word, word + "s", word + "es", word + "ed", word + "ing"}
    if word.endswith("e"):
        forms |= {word + "d", word[:-1] + "ing"}
    if word.endswith("y") and word[-2:-1] not in ("a", "e", "o", "u"):
        forms |= {word[:-1] + "ies", word[:-1] + "ied"}
    # A final consonant doubles after a single vowel: "submitted".
    if (len(word) > 2 and word[-1] not in "aeiouwxy"
            and word[-2] in "aeiou" and word[-3] not in "aeiou"):
        forms |= {word + word[-1] + "ed", word + word[-1] + "ing"}
    return forms


_IRREVERSIBLE_WORDS = frozenset(
    {form for word in _IRREVERSIBLE for form in _forms(word)} | set(_IRREGULAR))


def is_irreversible(description):
    # Whole words only: "order" is inside "border", "post" inside "postcode".
    words = set(re.findall(r"[a-z]+", (description or "").lower()))
    return bool(words & _IRREVERSIBLE_WORDS)


def _key_codes(key):
    """`system.parse_key`'s (modifiers, key code), or None for a key it cannot
    read, which is put to the user."""
    try:
        return system.parse_key(key or "")
    except ChannelError:
        return None


def is_caret_key(key):
    codes = _key_codes(key)
    return codes is not None and not codes[0] and codes[1] in _CARET_KEYS


def key_needs_approval(key, description, role=None):
    """Whether one keystroke is put to the user or merely announced. `role` is
    the focused control's, or None when it could not be read, which asks.
    The key is read by `system.parse_key`, the same reading that sends it, so
    every spelling the channel accepts is judged as the key it sends."""
    if is_irreversible(description):
        return True
    if is_caret_key(key):
        return role not in _CARET_ROLES
    codes = _key_codes(key)
    return codes is None or not (codes[1] == _NAVIGATION_KEY
                                 and codes[0] in _NAVIGATION_MODIFIERS)
