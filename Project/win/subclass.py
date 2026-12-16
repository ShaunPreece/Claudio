"""Window subclassing through comctl32 (SetWindowSubclass), for code that has to
see a native control's own messages, which wx does not pass on.

A subclass procedure must hand every message it does not consume to
`DefSubclassProc`, must never let a Python exception escape back into Windows,
and must remove itself on WM_NCDESTROY. Its callback object must stay
referenced for as long as it is installed: ctypes frees a callback nothing
holds, and Windows would then call freed memory.
"""

import ctypes
from ctypes import wintypes


LRESULT = ctypes.c_ssize_t
SUBCLASSPROC = ctypes.WINFUNCTYPE(
    LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
    ctypes.c_size_t, ctypes.c_size_t)
WM_NCDESTROY = 0x0082

_kernel32 = ctypes.WinDLL("kernel32")
_kernel32.GetModuleHandleW.argtypes = (wintypes.LPCWSTR,)
_kernel32.GetModuleHandleW.restype = wintypes.HMODULE


def comctl32():
    """The comctl32 already in the process. wx runs on version 6, a
    side-by-side copy; loading "comctl32" by name from here could bring in
    the system's version 5, which has no named SetWindowSubclass."""
    handle = _kernel32.GetModuleHandleW("comctl32.dll")
    lib = ctypes.WinDLL("comctl32", handle=handle) if handle else ctypes.WinDLL("comctl32")
    lib.SetWindowSubclass.argtypes = (wintypes.HWND, SUBCLASSPROC, ctypes.c_size_t, ctypes.c_size_t)
    lib.RemoveWindowSubclass.argtypes = (wintypes.HWND, SUBCLASSPROC, ctypes.c_size_t)
    lib.DefSubclassProc.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    lib.DefSubclassProc.restype = LRESULT
    return lib
