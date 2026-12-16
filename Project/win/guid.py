"""The Windows GUID structure, for the COM and shell calls made through ctypes
(UI Automation, audio sessions, known folders). Windows only.
"""

import ctypes
from ctypes import wintypes


class Guid(ctypes.Structure):
    _fields_ = [("data1", wintypes.DWORD), ("data2", wintypes.WORD),
                ("data3", wintypes.WORD), ("data4", ctypes.c_ubyte * 8)]


def guid(text):
    """A Guid from its braced string form, "{xxxxxxxx-xxxx-...}". Raises
    ValueError if Windows cannot parse it."""
    out = Guid()
    if ctypes.windll.ole32.CLSIDFromString(
            ctypes.c_wchar_p(text), ctypes.byref(out)) != 0:
        raise ValueError(f"bad guid {text}")
    return out
