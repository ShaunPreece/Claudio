"""Windows' hold on sleep (`stay_awake`).

A power request (`PowerCreateRequest`) rather than `SetThreadExecutionState`:
the latter belongs to the thread that set it and lapses when that thread ends,
while a request is a handle any thread can clear, and `powercfg /requests`
lists it under Claudio with the reason given. Only the system is held awake;
the screen still turns off.
"""

import ctypes
import ctypes.wintypes as wt

from applog import log


_POWER_REQUEST_CONTEXT_VERSION = 0
_POWER_REQUEST_CONTEXT_SIMPLE_STRING = 0x1
_POWER_REQUEST_SYSTEM_REQUIRED = 1


class _REASON_CONTEXT(ctypes.Structure):
    _fields_ = [("Version", wt.ULONG), ("Flags", wt.DWORD),
                ("SimpleReasonString", wt.LPWSTR)]


def _kernel32():
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.PowerCreateRequest.argtypes = [ctypes.POINTER(_REASON_CONTEXT)]
    k.PowerCreateRequest.restype = wt.HANDLE
    k.PowerSetRequest.argtypes = [wt.HANDLE, ctypes.c_int]
    k.PowerSetRequest.restype = wt.BOOL
    k.PowerClearRequest.argtypes = [wt.HANDLE, ctypes.c_int]
    k.PowerClearRequest.restype = wt.BOOL
    k.CloseHandle.argtypes = [wt.HANDLE]
    return k


_INVALID_HANDLE = wt.HANDLE(-1).value


def hold(reason):
    k = _kernel32()
    # The context points into this buffer, which must outlive the call.
    text = ctypes.create_unicode_buffer(reason)
    context = _REASON_CONTEXT(
        _POWER_REQUEST_CONTEXT_VERSION,
        _POWER_REQUEST_CONTEXT_SIMPLE_STRING,
        ctypes.cast(text, wt.LPWSTR))
    handle = k.PowerCreateRequest(ctypes.byref(context))
    if not handle or handle == _INVALID_HANDLE:
        log(f"stay awake: no power request ({ctypes.get_last_error()})",
            name="voice")
        return None
    if not k.PowerSetRequest(handle, _POWER_REQUEST_SYSTEM_REQUIRED):
        log(f"stay awake: refused ({ctypes.get_last_error()})", name="voice")
        k.CloseHandle(handle)
        return None
    return handle


def release(handle):
    k = _kernel32()
    k.PowerClearRequest(handle, _POWER_REQUEST_SYSTEM_REQUIRED)
    k.CloseHandle(handle)
