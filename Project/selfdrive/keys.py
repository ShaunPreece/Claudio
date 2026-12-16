"""The key codes the shared drive logic names. Keys are Windows virtual-key
codes on every system, the codes `global_hotkeys` takes as well; a Mac half
translates them to its own where it presses or claims a key.

How a key is named is the same on every system, so `read` splits a name such
as "ctrl+shift+s" for each system's `parse_key`, which looks up the codes."""

from selfdrive.channel import ChannelError


TAB = 0x09
RETURN = 0x0D
SHIFT = 0x10
PAGE_UP = 0x21
PAGE_DOWN = 0x22
END = 0x23
HOME = 0x24


# Punctuation keys by name, as Claude writes them in a description ("Ctrl+
# comma"). Each becomes its character, which the system then finds on the
# user's own layout. Matched with spaces and underscores taken out.
CHARACTER_NAMES = {
    "comma": ",", "period": ".", "dot": ".", "fullstop": ".",
    "slash": "/", "forwardslash": "/", "backslash": "\\",
    "semicolon": ";", "apostrophe": "'", "quote": "'",
    "minus": "-", "hyphen": "-", "dash": "-", "equals": "=", "equal": "=",
    "backtick": "`", "grave": "`",
    "leftbracket": "[", "openbracket": "[", "rightbracket": "]",
    "closebracket": "]",
}


def read(key, modifiers):
    """'ctrl+shift+s' as (modifier codes, key name), the codes looked up in
    `modifiers`, the system's {name: code}, each held once. The plus key is
    '+' on its own, 'ctrl++' or 'plus'. Case, spaces and underscores in a
    name do not matter, and a punctuation name is its character. Raises
    ChannelError for nothing named or a modifier `modifiers` lacks."""
    text = str(key).strip().lower()
    plus = text == "+" or text.endswith("++")
    if plus:
        text = text[:-1]
    parts = [p.strip() for p in text.split("+") if p.strip()]
    if plus:
        parts.append("+")
    if not parts:
        raise ChannelError("No key was named.")
    *held, name = parts
    unknown = [p for p in held if p not in modifiers]
    if unknown:
        raise ChannelError(f"{', '.join(unknown)} is not a modifier key.")
    mods = []
    for part in held:
        if modifiers[part] not in mods:
            mods.append(modifiers[part])
    if len(name) > 1:
        # "page down", "page_down" and "pagedown" alike.
        name = name.replace(" ", "").replace("_", "")
        name = CHARACTER_NAMES.get(name, name)
    if name == "plus":
        name = "+"
    return mods, name
