"""Windows' watch on the voice key and the listen lock key (`voice.trigger`).

A double tap is detected with Raw Input (`RegisterRawInputDevices` with `RIDEV_INPUTSINK`),
which sends this process a copy of every keystroke whichever window has focus.
NOT a `WH_KEYBOARD_LL` hook: a hook sits in the path of every keystroke on the
machine, so a slow callback delays all typing, and Windows silently uninstalls
a hook that stalls past about 300 ms. A Python callback can stall on the GIL
while Whisper or the engine is busy. Raw input only observes: a busy thread
reads its messages late and nothing else is affected.

A combination is a hot key (`RegisterHotKey`), delivered to the watcher
thread's queue.
"""

import ctypes
import ctypes.wintypes as wt
import threading
import traceback

from applog import log
from voice import keys
from voice.taps import TAPPED, WATCH_FAILED, DoubleTap, TriggerError


_VOICE_ID = 1
_LOCK_ID = 2
_ERROR_HOTKEY_ALREADY_REGISTERED = 1409

_WM_INPUT = 0x00FF
_WM_QUIT = 0x0012
_WM_HOTKEY = 0x0312
_RID_INPUT = 0x10000003
_RIM_TYPEKEYBOARD = 1
_RIDEV_INPUTSINK = 0x00000100
_RI_KEY_BREAK = 0x01
_HWND_MESSAGE = wt.HWND(-3)

_LRESULT = ctypes.c_ssize_t
_WNDPROC = ctypes.WINFUNCTYPE(_LRESULT, wt.HWND, wt.UINT, wt.WPARAM,
                              wt.LPARAM)


class _WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wt.UINT), ("lpfnWndProc", _WNDPROC),
        ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
        ("hInstance", wt.HINSTANCE), ("hIcon", wt.HICON),
        ("hCursor", wt.HANDLE), ("hbrBackground", wt.HBRUSH),
        ("lpszMenuName", wt.LPCWSTR), ("lpszClassName", wt.LPCWSTR),
    ]


class _RAWINPUTDEVICE(ctypes.Structure):
    _fields_ = [("usUsagePage", wt.USHORT), ("usUsage", wt.USHORT),
                ("dwFlags", wt.DWORD), ("hwndTarget", wt.HWND)]


class _RAWINPUTHEADER(ctypes.Structure):
    _fields_ = [("dwType", wt.DWORD), ("dwSize", wt.DWORD),
                ("hDevice", wt.HANDLE), ("wParam", wt.WPARAM)]


class _RAWKEYBOARD(ctypes.Structure):
    _fields_ = [("MakeCode", wt.USHORT), ("Flags", wt.USHORT),
                ("Reserved", wt.USHORT), ("VKey", wt.USHORT),
                ("Message", wt.UINT), ("ExtraInformation", wt.ULONG)]


class _RAWINPUT(ctypes.Structure):
    _fields_ = [("header", _RAWINPUTHEADER), ("keyboard", _RAWKEYBOARD)]


def _user32():
    u = ctypes.WinDLL("user32", use_last_error=True)
    u.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
    u.DefWindowProcW.restype = _LRESULT
    u.RegisterClassW.argtypes = [ctypes.POINTER(_WNDCLASSW)]
    u.RegisterClassW.restype = wt.ATOM
    u.CreateWindowExW.argtypes = [
        wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.HWND, wt.HMENU,
        wt.HINSTANCE, wt.LPVOID]
    u.CreateWindowExW.restype = wt.HWND
    u.RegisterRawInputDevices.argtypes = [
        ctypes.POINTER(_RAWINPUTDEVICE), wt.UINT, wt.UINT]
    u.GetRawInputData.argtypes = [wt.HANDLE, wt.UINT, wt.LPVOID,
                                  ctypes.POINTER(wt.UINT), wt.UINT]
    u.GetRawInputData.restype = wt.UINT
    u.DestroyWindow.argtypes = [wt.HWND]
    u.PostThreadMessageW.argtypes = [wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM]
    u.RegisterHotKey.argtypes = [wt.HWND, ctypes.c_int, wt.UINT, wt.UINT]
    u.UnregisterHotKey.argtypes = [wt.HWND, ctypes.c_int]
    return u


# ONE WINDOW CLASS AND ONE WINDOW PROCEDURE FOR THE PROCESS. A class name is
# registered once per process: registering it again fails quietly, and
# CreateWindowExW then builds the new window with the procedure of whichever
# trigger registered first. Voice restarts its trigger whenever the voice
# settings change, so a procedure of the trigger's own would leave every tap
# going to a stopped trigger, and to a callback ctypes may already have freed.
_CLASS_NAME = "ClaudioVoiceTrigger"
_class_lock = threading.Lock()
_class_proc = None        # held for the life of the process
_windows = {}             # message window handle -> Trigger


def _window_class(user32, hinstance):
    global _class_proc
    with _class_lock:
        if _class_proc is None:
            def proc(hwnd, msg, wparam, lparam):
                trigger = _windows.get(hwnd)
                if trigger is not None and msg == _WM_INPUT:
                    trigger._on_input(user32, lparam)
                return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

            _class_proc = _WNDPROC(proc)
            wc = _WNDCLASSW()
            wc.lpfnWndProc = _class_proc
            wc.hInstance = hinstance
            wc.lpszClassName = _CLASS_NAME
            user32.RegisterClassW(ctypes.byref(wc))
    return _CLASS_NAME


class Trigger:
    """Watches the keyboard on a dedicated thread and calls `on_trigger()`
    there each time the voice key (`keys.VoiceKey`) is used, and `on_lock()`
    for the listen lock key when there is one. The caller marshals to its own
    thread."""

    def __init__(self, on_trigger, voice_key=keys.DEFAULT, on_lock=None,
                 lock_key=None):
        # hot key id: (key, role, handler)
        self._watches = {_VOICE_ID: (voice_key, keys.VOICE, on_trigger)}
        if on_lock is not None and lock_key is not None:
            self._watches[_LOCK_ID] = (lock_key, keys.LOCK, on_lock)
        self._taps = {
            watch_id: DoubleTap(*TAPPED[key.kind])
            for watch_id, (key, _role, _handler) in self._watches.items()
            if key.is_double_tap}
        # Why the listen lock key could not be watched, or None. Voice still
        # starts without it.
        self.lock_error = None
        self._thread_id = None
        self._ready = threading.Event()
        self._error = None
        self._thread = threading.Thread(target=self._run, name="voice-trigger",
                                        daemon=True)

    def start(self):
        self._thread.start()
        self._ready.wait()
        if self._error is not None:
            raise TriggerError(self._error)

    def stop(self):
        """Safe to call more than once. Waits for the watcher to finish, so a
        trigger started next takes over the keyboard from a finished one."""
        if self._thread_id is not None:
            _user32().PostThreadMessageW(self._thread_id, _WM_QUIT, 0, 0)
            self._thread_id = None
            self._thread.join(timeout=2)

    # ---- trigger thread --------------------------------------------------

    def _on_input(self, user32, lparam):
        import time

        event = _read_key(user32, lparam)
        if event is None:
            return
        vk, down = event
        at = time.monotonic()
        for watch_id, taps in list(self._taps.items()):
            if taps.feed(vk, down, at):
                self._fire(watch_id)

    def _fire(self, watch_id=_VOICE_ID):
        _key, role, handler = self._watches[watch_id]
        try:
            handler()
        except Exception:
            # The watcher must outlive a broken handler, or voice goes dead.
            log(f"{role.name} handler failed: " + traceback.format_exc(),
                name="voice")

    def _fail(self, watch_id, message):
        """Voice cannot start without its own key; the lock key is optional."""
        if watch_id == _VOICE_ID:
            self._error = message
        else:
            self.lock_error = message
            del self._watches[watch_id]
            self._taps.pop(watch_id, None)

    def _run(self):
        registered = []
        hwnd = None
        try:
            user32 = _user32()
            kernel32 = ctypes.windll.kernel32
            for watch_id, (key, role, _handler) in list(self._watches.items()):
                if key.is_double_tap:
                    continue
                # No window: the hot key is posted to this thread's queue.
                modifiers, vk = key.hotkey()
                if user32.RegisterHotKey(None, watch_id, modifiers, vk):
                    registered.append(watch_id)
                else:
                    self._fail(watch_id, taken_message(
                        key, ctypes.get_last_error(), starting=True,
                        role=role))
            if self._error is None and self._taps:
                hwnd = self._watch_raw_input(user32, kernel32)
            if self._error is not None:
                return
            self._thread_id = kernel32.GetCurrentThreadId()
            self._ready.set()
            msg = wt.MSG()
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == _WM_HOTKEY:
                    if msg.wParam in self._watches:
                        self._fire(msg.wParam)
                    continue
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        except Exception:
            log("voice key watch failed: " + traceback.format_exc(),
                name="voice")
            self._error = WATCH_FAILED
        finally:
            # `start` waits on this, so it is set on every path out.
            self._ready.set()
            for watch_id in registered:
                user32.UnregisterHotKey(None, watch_id)
            if hwnd:
                _windows.pop(hwnd, None)
                user32.DestroyWindow(hwnd)

    def _watch_raw_input(self, user32, kernel32):
        """The message window the double taps arrive at, or None with the
        failure recorded against each key that needed it."""
        # Declared, or ctypes cuts the 64-bit handle to an int and
        # RegisterClassW reads through the stump.
        kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
        kernel32.GetModuleHandleW.restype = wt.HMODULE
        hinstance = kernel32.GetModuleHandleW(None)
        hwnd = user32.CreateWindowExW(
            0, _window_class(user32, hinstance), None, 0, 0, 0, 0, 0,
            _HWND_MESSAGE, None, hinstance, None)
        if hwnd:
            _windows[hwnd] = self
        # Registration is per process and names one target window, so this
        # takes the keyboard over from any trigger before it.
        device = _RAWINPUTDEVICE(0x01, 0x06, _RIDEV_INPUTSINK, hwnd)
        if hwnd and user32.RegisterRawInputDevices(
                ctypes.byref(device), 1, ctypes.sizeof(device)):
            return hwnd
        error = ctypes.get_last_error()
        for watch_id in list(self._taps):
            _key, role, _handler = self._watches[watch_id]
            self._fail(watch_id, f"Could not watch the keyboard for {role.name} "
                                 f"(Windows error {error}).")
        if hwnd:
            _windows.pop(hwnd, None)
            user32.DestroyWindow(hwnd)
        return None


def taken_message(voice_key, error, starting=False, role=keys.VOICE):
    return keys.unavailable(voice_key, role,
                            error == _ERROR_HOTKEY_ALREADY_REGISTERED,
                            f"Windows error {error}", starting)


def probe(voice_key, role=keys.VOICE):
    """None if Windows would give this combination to Claudio now, otherwise
    a sentence saying why not. Registered and released at once, on the
    calling thread."""
    user32 = _user32()
    modifiers, vk = voice_key.hotkey()
    probe_id = 0xBFFE
    if not user32.RegisterHotKey(None, probe_id, modifiers, vk):
        return taken_message(voice_key, ctypes.get_last_error(), role=role)
    user32.UnregisterHotKey(None, probe_id)
    return None


def _read_key(user32, lparam):
    """(virtual key, is_press) from a WM_INPUT, or None for anything to
    ignore."""
    raw = _RAWINPUT()
    size = wt.UINT(ctypes.sizeof(raw))
    got = user32.GetRawInputData(lparam, _RID_INPUT, ctypes.byref(raw),
                                 ctypes.byref(size),
                                 ctypes.sizeof(_RAWINPUTHEADER))
    if got in (0, 0xFFFFFFFF) or raw.header.dwType != _RIM_TYPEKEYBOARD:
        return None
    # Injected keystrokes carry no device. Ignoring them is what stops Self
    # Drive's screen reader silencer, which taps Control, from triggering
    # voice when it silences twice in quick succession.
    if not raw.header.hDevice:
        return None
    return raw.keyboard.VKey, not (raw.keyboard.Flags & _RI_KEY_BREAK)
