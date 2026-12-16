"""Which modifier chord can Self Drive actually have for its hotkeys?

RegisterHotKey is the only authority. It refuses WITHOUT A REASON: it never says
who holds a combination, and guessing from what "should" be free is how a
shortcut ships dead. So ask it, rather than reasoning about it.

Registers and immediately unregisters, so nothing is taken from anything while
this runs.

READ ONE CAVEAT INTO EVERY RESULT: a combination another program of the user's
is holding right now reads as taken, and one it would hold when running reads as
free if it is closed. Note what was running when the probe was taken.

    python DevTools/probe_selfdrive_chords.py [KEY ...]
"""
import ctypes
import sys
from ctypes import wintypes


MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
_user32.RegisterHotKey.restype = wintypes.BOOL
_user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
_user32.UnregisterHotKey.restype = wintypes.BOOL

CHORDS = [
    ("ctrl+alt+shift", MOD_CONTROL | MOD_ALT | MOD_SHIFT),
    ("ctrl+alt+win", MOD_CONTROL | MOD_ALT | MOD_WIN),
    ("ctrl+alt+win+shift", MOD_CONTROL | MOD_ALT | MOD_WIN | MOD_SHIFT),
    ("ctrl+win", MOD_CONTROL | MOD_WIN),
    ("ctrl+win+shift", MOD_CONTROL | MOD_WIN | MOD_SHIFT),
    ("alt+win", MOD_ALT | MOD_WIN),
    ("alt+win+shift", MOD_ALT | MOD_WIN | MOD_SHIFT),
    ("alt+shift", MOD_ALT | MOD_SHIFT),
    ("ctrl+shift", MOD_CONTROL | MOD_SHIFT),
    ("ctrl+alt", MOD_CONTROL | MOD_ALT),
]

# Each action wants one memorable key, plus function keys as the
# AltGr-proof option: AltGr is Ctrl+Alt on a UK layout, so a Ctrl+Alt letter
# hotkey eats that letter's AltGr character machine-wide, while function keys
# carry no AltGr character at all.
KEYS = {
    "Enter": 0x0D,
    "Q": ord("Q"),
    "S": ord("S"),
    "T": ord("T"),
    "R": ord("R"),
    "F9": 0x78,
    "F10": 0x79,
    "F11": 0x7A,
    "F12": 0x7B,
    "Space": 0x20,
    "Backslash": 0xDC,
}


def free(mods, vk):
    if not _user32.RegisterHotKey(None, 0xC1A0, mods | MOD_NOREPEAT, vk):
        return False
    _user32.UnregisterHotKey(None, 0xC1A0)
    return True


def main():
    wanted = sys.argv[1:] or list(KEYS)
    unknown = [k for k in wanted if k not in KEYS]
    if unknown:
        print(f"Unknown key names: {', '.join(unknown)}")
        print(f"Known: {', '.join(KEYS)}")
        return 2
    print(f"Probing {len(wanted)} keys against {len(CHORDS)} chords.\n")
    for name, mods in CHORDS:
        got = [k for k in wanted if free(mods, KEYS[k])]
        missing = [k for k in wanted if k not in got]
        print(f"  {name:20s} free {len(got)}/{len(wanted)}"
              + (f"   REFUSED: {', '.join(missing)}" if missing else "   ALL FREE"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
