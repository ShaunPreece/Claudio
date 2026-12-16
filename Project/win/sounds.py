"""Windows' cue player (`sounds`): winsound and the foreground window."""

import ctypes
import os
import winsound


_user32 = ctypes.WinDLL("user32")
_user32.GetForegroundWindow.restype = ctypes.c_void_p
_user32.GetWindowThreadProcessId.argtypes = [
    ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]


def play_wav(path):
    try:
        # SND_NODEFAULT avoids the Windows default ding if the file is
        # somehow missing.
        winsound.PlaySound(
            path, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT
        )
    except RuntimeError:
        # PlaySound raises this when it cannot play at all, as with no audio
        # device.
        pass


def in_foreground():
    hwnd = _user32.GetForegroundWindow()
    if not hwnd:
        return False  # between windows, mid Alt+Tab
    pid = ctypes.c_ulong()
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value == os.getpid()
