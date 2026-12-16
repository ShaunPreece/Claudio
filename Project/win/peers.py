"""Windows' channel between Claudio processes (`peers`): a named pipe per
process, carrying its pid. A pipe disappears with its process, so listing
\\\\.\\pipe\\ finds exactly the live ones."""

import ctypes
import os


FAMILY = "AF_PIPE"

_PIPE_ROOT = "\\\\.\\pipe\\"

# Pipes are visible machine-wide, so the name carries the user and one
# person's update never reaches another account's windows.
_PREFIX = "Claudio-peer-{}-".format(
    "".join(c for c in os.environ.get("USERNAME", "").lower() if c.isalnum()))

_SYNCHRONIZE = 0x00100000
_INFINITE = 0xFFFFFFFF
_WAIT_FAILED = 0xFFFFFFFF
# WaitForMultipleObjects takes 64 handles at most, one of them the wake
# event. More Claudio processes than that and the rest go unwatched until one
# of the watched ones ends, which re-reads the list anyway.
MAX_WATCHED = 63
# How long a pid that will not open is left before looking again. An
# immediate retry would spin on a handle that never opens.
_RETRY_MS = 1000


def address(pid):
    return f"{_PIPE_ROOT}{_PREFIX}{pid}"


def before_listening(own_address):
    pass


def listening_pids():
    try:
        names = os.listdir(_PIPE_ROOT)
    except OSError:
        return []
    pids = []
    for name in names:
        if name.startswith(_PREFIX):
            try:
                pids.append(int(name[len(_PREFIX):]))
            except ValueError:
                continue
    return pids


class ExitWaiter:
    """Waits on process handles themselves, so a process that crashes is
    noticed as fast as one that closed."""

    def __init__(self):
        k = ctypes.WinDLL("kernel32", use_last_error=True)
        k.CreateEventW.restype = ctypes.c_void_p
        k.OpenProcess.restype = ctypes.c_void_p
        k.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
        k.CloseHandle.argtypes = [ctypes.c_void_p]
        k.SetEvent.argtypes = [ctypes.c_void_p]
        k.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        k.WaitForMultipleObjects.argtypes = [
            ctypes.c_ulong, ctypes.c_void_p, ctypes.c_int, ctypes.c_ulong]
        self._kernel32 = k
        # Auto-reset: a wake arriving during a callback must not be lost,
        # and one already consumed must not wake the next wait as well.
        self._wake = k.CreateEventW(None, False, False, None)

    @property
    def usable(self):
        return bool(self._wake)

    def wake(self):
        self._kernel32.SetEvent(self._wake)

    def wait(self, pids):
        handles, complete = self._open(pids)
        try:
            if not complete:
                self._kernel32.WaitForSingleObject(self._wake, _RETRY_MS)
                return True
            count = len(handles) + 1
            array = (ctypes.c_void_p * count)(*handles, self._wake)
            # A failing wait returns at once, so carrying on would spin.
            return self._kernel32.WaitForMultipleObjects(
                count, array, False, _INFINITE) != _WAIT_FAILED
        finally:
            for handle in handles:
                self._kernel32.CloseHandle(handle)

    def _open(self, pids):
        """Handles for `pids`, and whether every one of them opened. A pid
        that will not open has usually gone since it was listed."""
        handles = []
        for pid in pids:
            handle = self._kernel32.OpenProcess(_SYNCHRONIZE, False, pid)
            if not handle:
                return handles, False
            handles.append(handle)
        return handles, True
