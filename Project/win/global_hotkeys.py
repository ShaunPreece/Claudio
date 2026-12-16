"""Windows' keys that answer from any app (`global_hotkeys`), through
RegisterHotKey on one chord.

`DevTools/probe_selfdrive_chords.py` asks RegisterHotKey which keys on a chord
are free.
"""

import ctypes
import ctypes.wintypes
import threading

import win32con

from applog import log as _log


# MOD_NOREPEAT: without it, a held key auto-repeats, through several steps of
# a Self Drive run.
MOD_NOREPEAT = 0x4000

# Ctrl+Windows+Shift. Ruled out:
#
#   - Anything Ctrl+Alt: on a UK or international layout AltGr IS Ctrl+Alt, so
#     the hotkey would eat that key's AltGr character machine-wide.
#   - Ctrl+Alt+Shift, which Access Caster ships its whole shortcut set on. It
#     reads as free whenever Access Caster is closed, so a probe will not warn.
#
# Space is the one key this chord cannot have.
_MODS = win32con.MOD_CONTROL | win32con.MOD_WIN | win32con.MOD_SHIFT | MOD_NOREPEAT

_WM_QUIT = 0x0012

CHORD_NAME = "control, windows, shift"


class HotkeyError(RuntimeError):
    """`RegisterHotKey` reports a taken key only through its return value."""


class Hotkeys:
    """Registration and the message loop live on one dedicated thread:
    `RegisterHotKey` posts WM_HOTKEY to the thread that registered, and on the
    wx main thread wx's own loop would swallow it. Callbacks run on the hotkey
    thread; the caller marshals.
    """

    def __init__(self, on_press, bindings, key_names, purpose):
        self._on_press = on_press
        self._bindings = dict(bindings)
        self._key_names = key_names
        self._purpose = purpose
        self._thread_id = None
        self._ready = threading.Event()
        self._error = None
        self._user32 = ctypes.windll.user32
        self._thread = threading.Thread(
            target=self._run, name="selfdrive-hotkeys", daemon=True
        )

    def start(self):
        self._thread.start()
        self._ready.wait()
        if self._error is not None:
            raise HotkeyError(self._error)

    def stop(self):
        if self._thread_id is not None:
            self._user32.PostThreadMessageW(self._thread_id, _WM_QUIT, 0, 0)
            self._thread_id = None

    # ---- hotkey thread ---------------------------------------------------

    def _run(self):
        self._thread_id = ctypes.windll.kernel32.GetCurrentThreadId()
        ids = {}
        taken = []
        for index, (action, vk) in enumerate(sorted(self._bindings.items()), start=1):
            # hwnd 0 delivers WM_HOTKEY to this thread's message queue rather
            # than to a window, which is what lets a GUI-less thread own them.
            if self._user32.RegisterHotKey(None, index, _MODS, vk):
                ids[index] = action
            else:
                taken.append(self._key_names.get(action, action))
        if taken:
            for index in ids:
                self._user32.UnregisterHotKey(None, index)
            self._error = (
                "Another program is already using "
                + ", ".join(taken)
                + ". " + self._purpose
            )
            self._ready.set()
            return
        self._ready.set()
        try:
            self._pump(ids)
        finally:
            for index in ids:
                self._user32.UnregisterHotKey(None, index)

    def _pump(self, ids):
        msg = ctypes.wintypes.MSG()
        while self._user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == win32con.WM_HOTKEY:
                action = ids.get(msg.wParam)
                if action is not None:
                    try:
                        self._on_press(action)
                    except Exception as exc:
                        # Logged, not raised: the abort key has to keep working
                        # even when whatever handles continue has broken.
                        _log(f"hotkeys: {action} handler failed: "
                             f"{type(exc).__name__}: {exc}")
