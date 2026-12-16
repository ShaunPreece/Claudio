"""Windows' virtual-key codes to Mac key codes, for the keys Claudio presses
(`mac.selfdrive.keyboard`) and claims as hot keys (`mac.hot_keys`).

The app writes every key in Windows' codes (`voice.keys`, `selfdrive.keys`).
A Mac key code names a key's position, so each letter and symbol here is the
key in that place on a US keyboard.
"""

_VK_F1 = 0x70
# F1 to F12.
_FUNCTION_CODES = (122, 120, 99, 118, 96, 97, 98, 100, 101, 109, 103, 111)

# The keys that type a character.
CHARACTER_KEYS = {
    **dict(zip(map(ord, "ASDFHGZXCVBQWERYT"),
               (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 12, 13, 14, 15, 16, 17),
               strict=True)),
    **dict(zip(map(ord, "OUIPLJKNM"),
               (31, 32, 34, 35, 37, 38, 40, 45, 46), strict=True)),
    **dict(zip(map(ord, "1234659780"),
               (18, 19, 20, 21, 22, 23, 25, 26, 28, 29), strict=True)),
    0xBB: 24,   # = and +
    0xBD: 27,   # - and _
    0xDD: 30,   # ] and }
    0xDB: 33,   # [ and {
    0xDE: 39,   # ' and "
    0xBA: 41,   # ; and :
    0xDC: 42,   # \ and |
    0xBC: 43,   # , and <
    0xBF: 44,   # / and ?
    0xBE: 47,   # . and >
    0xC0: 50,   # ` and ~
    0xE2: 10,   # the ISO key beside the left Shift (VK_OEM_102)
}

MAC_CODES = {
    **CHARACTER_KEYS,
    0x0D: 36,   # Return
    0x09: 48,   # Tab
    0x20: 49,   # Space
    0x08: 51,   # Backspace, the Mac's Delete
    0x1B: 53,   # Escape
    0x2E: 117,  # Delete, the Mac's forward Delete
    0x2D: 114,  # Insert, the Mac's Help
    0x24: 115,  # Home
    0x23: 119,  # End
    0x21: 116,  # Page Up
    0x22: 121,  # Page Down
    0x25: 123,  # Left
    0x27: 124,  # Right
    0x28: 125,  # Down
    0x26: 126,  # Up
    **{_VK_F1 + n: code for n, code in enumerate(_FUNCTION_CODES)},
    0x5B: 55,   # the Windows key, Command
    0x10: 56,   # Shift
    0x12: 58,   # Alt, Option
    0x11: 59,   # Control
}
