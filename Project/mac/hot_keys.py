"""Key combinations that answer from any app, through Carbon's
RegisterEventHotKey: the voice key and listen lock key when they are
combinations (`mac.voice_trigger`), and the approval keys
(`mac.global_hotkeys`). No permission is needed.

Carbon delivers a hot key to the application's event target, which the main
thread's run loop (wx's) serves, so every call here is made on the main
thread (`mac.main_thread.on_main`), and a press is handed to `on_press`
there. A combination another app already claimed through Carbon is refused
(eventHotKeyExistsErr); one the system keeps for itself, such as
Command+Space, is not reported.

Keys are written as Windows' virtual-key codes and modifier flags
(`voice.keys`), translated here. A Mac key code names a key's position, so on
a layout other than US English a letter is the key where that letter is on a
US keyboard.
"""

import ctypes
import ctypes.util
import itertools
import traceback

from applog import log

from .key_codes import MAC_CODES


EXISTS = -9878           # eventHotKeyExistsErr
_EXCLUSIVE = 1           # kEventHotKeyExclusive
_SIGNATURE = 0x436C6175  # 'Clau'
_KEYBOARD_CLASS = 0x6B657962   # 'keyb'
_HOT_KEY_PRESSED = 5
_DIRECT_OBJECT = 0x2D2D2D2D    # '----'
_HOT_KEY_ID_TYPE = 0x686B6964  # 'hkid'

# Windows' modifier flags to Carbon's: Alt is Option, Windows is Command.
_MODIFIERS = {0x0001: 0x0800, 0x0002: 0x1000, 0x0004: 0x0200, 0x0008: 0x0100}


class _HotKeyId(ctypes.Structure):
    _fields_ = [("signature", ctypes.c_uint32), ("id", ctypes.c_uint32)]


class _EventTypeSpec(ctypes.Structure):
    _fields_ = [("eventClass", ctypes.c_uint32), ("eventKind", ctypes.c_uint32)]


_HANDLER = ctypes.CFUNCTYPE(ctypes.c_int32, ctypes.c_void_p, ctypes.c_void_p,
                            ctypes.c_void_p)

_carbon = None
_handler = None     # held for the life of the process: ctypes frees it else
_pressed = {}       # hot key id: on_press
_ids = itertools.count(1)


def _library():
    global _carbon
    if _carbon is None:
        carbon = ctypes.CDLL(ctypes.util.find_library("Carbon"))
        carbon.GetApplicationEventTarget.restype = ctypes.c_void_p
        carbon.RegisterEventHotKey.argtypes = [
            ctypes.c_uint32, ctypes.c_uint32, _HotKeyId, ctypes.c_void_p,
            ctypes.c_uint32, ctypes.POINTER(ctypes.c_void_p)]
        carbon.RegisterEventHotKey.restype = ctypes.c_int32
        carbon.UnregisterEventHotKey.argtypes = [ctypes.c_void_p]
        carbon.UnregisterEventHotKey.restype = ctypes.c_int32
        carbon.InstallEventHandler.argtypes = [
            ctypes.c_void_p, _HANDLER, ctypes.c_uint32,
            ctypes.POINTER(_EventTypeSpec), ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_void_p)]
        carbon.InstallEventHandler.restype = ctypes.c_int32
        carbon.GetEventParameter.argtypes = [
            ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32,
            ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p,
            ctypes.c_void_p]
        carbon.GetEventParameter.restype = ctypes.c_int32
        _carbon = carbon
    return _carbon


def _on_hot_key(_call, event, _user_data):
    key_id = _HotKeyId()
    try:
        if _carbon.GetEventParameter(
                event, _DIRECT_OBJECT, _HOT_KEY_ID_TYPE, None,
                ctypes.sizeof(key_id), None, ctypes.byref(key_id)) == 0:
            on_press = _pressed.get(key_id.id)
            if on_press is not None:
                on_press()
    except Exception:
        log("hot key handler failed: " + traceback.format_exc())
    return 0


def _install_handler():
    global _handler
    if _handler is not None:
        return
    carbon = _library()
    handler = _HANDLER(_on_hot_key)
    spec = _EventTypeSpec(_KEYBOARD_CLASS, _HOT_KEY_PRESSED)
    status = carbon.InstallEventHandler(
        carbon.GetApplicationEventTarget(), handler, 1, ctypes.byref(spec),
        None, None)
    if status != 0:
        raise OSError(f"InstallEventHandler failed: {status}")
    _handler = handler


def carbon_key(modifiers, vk):
    """(Mac key code, Carbon modifiers) for Windows' flags and virtual key,
    or None for a key the Mac has no code for here."""
    code = MAC_CODES.get(vk)
    if code is None:
        return None
    mask = 0
    for flag, carbon_flag in _MODIFIERS.items():
        if modifiers & flag:
            mask |= carbon_flag
    return code, mask


class HotKey:
    """One claimed combination. Make and release it on the main thread."""

    def __init__(self, ref, key_id):
        self._ref = ref
        self._id = key_id

    def release(self):
        if self._ref is not None:
            _pressed.pop(self._id, None)
            _library().UnregisterEventHotKey(self._ref)
            self._ref = None


def claim(modifiers, vk, on_press):
    """A HotKey calling `on_press()` on the main thread at each press, or
    the OSStatus it was refused with (EXISTS when another app holds it).
    Main thread only."""
    translated = carbon_key(modifiers, vk)
    if translated is None:
        return -1
    _install_handler()
    code, mask = translated
    key_id = next(_ids)
    ref = ctypes.c_void_p()
    status = _library().RegisterEventHotKey(
        code, mask, _HotKeyId(_SIGNATURE, key_id),
        _library().GetApplicationEventTarget(), _EXCLUSIVE, ctypes.byref(ref))
    if status != 0:
        return status
    _pressed[key_id] = on_press
    return HotKey(ref, key_id)

