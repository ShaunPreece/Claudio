"""Windows' default sound devices (`sound_devices`), as the wave mapper
prefers them, which are the defaults Windows' Sound settings choose. A
device's number shifts as others connect, so its name is its identity.
Windows gives the wave functions names of 31 characters at most.

How the default microphone is connected comes from its audio endpoint
(MMDevice), found through the wave device's own endpoint ID so that it is the
same device the wave mapper opens. The endpoint's enumerator names the bus its
driver sits on: "USB", "HDAUDIO", "ROOT" for a virtual device, and a name
starting "BTH" for every Bluetooth one (BTHENUM, BTHHFENUM for the hands-free
profile a headset's microphone uses, BTHLEDEVICE for LE Audio)."""

import ctypes
from ctypes import POINTER, byref, c_long, c_void_p, wintypes

from win.com import Interface
from win.guid import Guid, guid


_winmm = ctypes.WinDLL("winmm")
_ole32 = ctypes.windll.ole32

_WAVE_MAPPER = 0xFFFFFFFF
_DRVM_MAPPER_PREFERRED_GET = 0x2015
_DRV_QUERYFUNCTIONINSTANCEID = 0x0811
_DRV_QUERYFUNCTIONINSTANCEIDSIZE = 0x0812

_CLSCTX_ALL = 0x17
_COINIT_MULTITHREADED = 0x0
_STGM_READ = 0
_VT_LPWSTR = 31
_CLSID_MM_DEVICE_ENUMERATOR = "{BCDE0395-E52F-467C-8E3D-C4579291692E}"
_IID_IMM_DEVICE_ENUMERATOR = "{A95664D2-9614-4F35-A746-DE8DB63617E6}"
# PKEY_Device_EnumeratorName.
_ENUMERATOR_NAME = ("{A45C254E-DF1C-4EFD-8020-67D146A850E0}", 24)


class _InCaps(ctypes.Structure):
    _fields_ = [("wMid", wintypes.WORD), ("wPid", wintypes.WORD),
                ("vDriverVersion", wintypes.UINT),
                ("szPname", wintypes.WCHAR * 32),
                ("dwFormats", wintypes.DWORD), ("wChannels", wintypes.WORD),
                ("wReserved1", wintypes.WORD)]


class _OutCaps(ctypes.Structure):
    _fields_ = _InCaps._fields_ + [("dwSupport", wintypes.DWORD)]


_DWORD_P = ctypes.POINTER(wintypes.DWORD)
for _message in (_winmm.waveInMessage, _winmm.waveOutMessage):
    _message.argtypes = [ctypes.c_void_p, wintypes.UINT, _DWORD_P, _DWORD_P]
    _message.restype = wintypes.UINT
_winmm.waveInGetDevCapsW.argtypes = [
    ctypes.c_size_t, ctypes.POINTER(_InCaps), wintypes.UINT]
_winmm.waveInGetDevCapsW.restype = wintypes.UINT
_winmm.waveOutGetDevCapsW.argtypes = [
    ctypes.c_size_t, ctypes.POINTER(_OutCaps), wintypes.UINT]
_winmm.waveOutGetDevCapsW.restype = wintypes.UINT
# The same export again, for the endpoint ID messages, whose second parameter
# is a size passed by value rather than a pointer.
_wave_in_query = ctypes.WINFUNCTYPE(
    wintypes.UINT, c_void_p, wintypes.UINT, c_void_p, ctypes.c_size_t)(
        ("waveInMessage", _winmm))


class _PropertyKey(ctypes.Structure):
    _fields_ = [("fmtid", Guid), ("pid", wintypes.DWORD)]


class _PropVariant(ctypes.Structure):
    # The union is 16 bytes on 64-bit Windows; only its string pointer is read.
    _fields_ = [("vt", wintypes.USHORT), ("reserved1", wintypes.WORD),
                ("reserved2", wintypes.WORD), ("reserved3", wintypes.WORD),
                ("pointer", c_void_p), ("padding", ctypes.c_ubyte * 8)]


def defaults():
    return (_preferred(_winmm.waveInMessage, _winmm.waveInGetDevCapsW,
                       _InCaps),
            _preferred(_winmm.waveOutMessage, _winmm.waveOutGetDevCapsW,
                       _OutCaps))


def input_is_bluetooth():
    device = _preferred_device(_winmm.waveInMessage)
    endpoint = None if device is None else _endpoint_id(device)
    if endpoint is None:
        return None
    enumerator = _enumerator_name(endpoint)
    return None if enumerator is None else is_bluetooth_bus(enumerator)


def is_bluetooth_bus(enumerator):
    """Whether an endpoint's enumerator name is a Bluetooth bus."""
    return enumerator.upper().startswith("BTH")


def _preferred_device(message):
    device, flags = wintypes.DWORD(), wintypes.DWORD()
    if message(_WAVE_MAPPER, _DRVM_MAPPER_PREFERRED_GET,
               ctypes.byref(device), ctypes.byref(flags)):
        return None
    return device.value


def _preferred(message, get_caps, caps_type):
    device = _preferred_device(message)
    if device is None:
        return None
    caps = caps_type()
    if get_caps(device, ctypes.byref(caps), ctypes.sizeof(caps)):
        return None
    return caps.szPname, caps.szPname


def _endpoint_id(device):
    """The MMDevice endpoint ID of wave input device number `device`. A
    device number stands in for the handle these messages take."""
    size = wintypes.ULONG()
    if _wave_in_query(device, _DRV_QUERYFUNCTIONINSTANCEIDSIZE,
                      ctypes.addressof(size), 0) or not size.value:
        return None
    buffer = ctypes.create_unicode_buffer(size.value // 2)
    if _wave_in_query(device, _DRV_QUERYFUNCTIONINSTANCEID,
                      ctypes.addressof(buffer), size.value):
        return None
    return buffer.value or None


def _call(com, index, argtypes, *args):
    # c_long rather than HRESULT, so `Interface.call` raises ComError.
    com.call(index, ctypes.WINFUNCTYPE(c_long, c_void_p, *argtypes), *args)


def _enumerator_name(endpoint):
    """The enumerator name of the endpoint whose ID is `endpoint`, or None if
    COM cannot say. Callable from any thread: one already in an apartment
    keeps it."""
    started = _ole32.CoInitializeEx(None, _COINIT_MULTITHREADED)
    held = []
    try:
        out = c_void_p()
        if _ole32.CoCreateInstance(
                byref(guid(_CLSID_MM_DEVICE_ENUMERATOR)), None, _CLSCTX_ALL,
                byref(guid(_IID_IMM_DEVICE_ENUMERATOR)), byref(out)):
            return None
        enumerator = Interface(out.value)
        held.append(enumerator)
        out = c_void_p()
        # IMMDeviceEnumerator::GetDevice.
        _call(enumerator, 5, [wintypes.LPCWSTR, POINTER(c_void_p)],
              endpoint, byref(out))
        device = Interface(out.value)
        held.append(device)
        out = c_void_p()
        # IMMDevice::OpenPropertyStore.
        _call(device, 4, [wintypes.DWORD, POINTER(c_void_p)],
              _STGM_READ, byref(out))
        store = Interface(out.value)
        held.append(store)
        key = _PropertyKey(guid(_ENUMERATOR_NAME[0]), _ENUMERATOR_NAME[1])
        value = _PropVariant()
        # IPropertyStore::GetValue.
        _call(store, 5, [POINTER(_PropertyKey), POINTER(_PropVariant)],
              byref(key), byref(value))
        try:
            if value.vt != _VT_LPWSTR or not value.pointer:
                return None
            return ctypes.wstring_at(value.pointer)
        finally:
            _ole32.PropVariantClear(byref(value))
    except OSError:
        return None
    finally:
        for com in reversed(held):
            com.release()
        # S_OK or S_FALSE: this call joined the thread to COM, so it leaves.
        if started in (0, 1):
            _ole32.CoUninitialize()
