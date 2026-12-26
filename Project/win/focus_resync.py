"""Windows' half of `focus_resync`: a WinEvent hook on foreground changes,
and the focus event Windows raises itself when a control gains focus."""

import ctypes
import os
import threading
from ctypes import wintypes

from applog import log


# Private instance: the argtypes set below would otherwise apply to every
# module's calls through the shared `ctypes.windll.user32`.
user32 = ctypes.WinDLL("user32", use_last_error=True)

EVENT_SYSTEM_FOREGROUND = 0x0003
EVENT_OBJECT_FOCUS = 0x8005
OBJID_CLIENT = -4
CHILDID_SELF = 0
WINEVENT_OUTOFCONTEXT = 0x0000
# The events of this process's own windows are never strays, and skipping
# them spares the callback every foreground change Claudio makes itself.
WINEVENT_SKIPOWNPROCESS = 0x0002

_HOOK_PROC = ctypes.WINFUNCTYPE(
    None, wintypes.HANDLE, wintypes.DWORD, wintypes.HWND,
    wintypes.LONG, wintypes.LONG, wintypes.DWORD, wintypes.DWORD)

user32.SetWinEventHook.restype = wintypes.HANDLE
user32.SetWinEventHook.argtypes = [
    wintypes.DWORD, wintypes.DWORD, wintypes.HMODULE, _HOOK_PROC,
    wintypes.DWORD, wintypes.DWORD, wintypes.DWORD]
user32.GetForegroundWindow.restype = wintypes.HWND
user32.GetWindowThreadProcessId.argtypes = [
    wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.NotifyWinEvent.argtypes = [
    wintypes.DWORD, wintypes.HWND, wintypes.LONG, wintypes.LONG]

# The callback must outlive the hook, which lasts as long as the process.
_proc = None


def _front_is_ours():
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(user32.GetForegroundWindow(),
                                    ctypes.byref(pid))
    return pid.value == os.getpid()


def watch_stray_foreground(on_stray):
    global _proc
    if _proc is not None:
        return

    def on_event(_hook, _event, hwnd, _obj, _child, _thread, _ms):
        try:
            if hwnd and _front_is_ours():
                on_stray()
        except Exception:
            # An exception escaping a ctypes callback goes to stderr, which
            # the windowed app does not have.
            pass

    _proc = _HOOK_PROC(on_event)
    ready = threading.Event()

    def hook_loop():
        # An out-of-context hook is called inside the message loop of the
        # thread that set it, so this thread does nothing else. A daemon:
        # the hook ends with the process.
        hook = user32.SetWinEventHook(
            EVENT_SYSTEM_FOREGROUND, EVENT_SYSTEM_FOREGROUND, None, _proc, 0, 0,
            WINEVENT_OUTOFCONTEXT | WINEVENT_SKIPOWNPROCESS)
        error = ctypes.get_last_error()
        ready.set()
        if not hook:
            log(f"focus resync: stray foreground events are not watched, "
                f"Windows error {error}", name="foreground")
            return
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

    threading.Thread(target=hook_loop, daemon=True,
                     name="stray-foreground").start()
    ready.wait(2.0)


def tell_focus(window):
    # The event Windows itself raises for a control gaining focus (OBJID_CLIENT
    # on the control's own window), so every reader takes it the same way.
    user32.NotifyWinEvent(EVENT_OBJECT_FOCUS, window.GetHandle(),
                          OBJID_CLIENT, CHILDID_SELF)
