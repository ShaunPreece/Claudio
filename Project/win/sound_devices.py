"""Windows' default sound devices (`sound_devices`), as the wave mapper
prefers them, which are the defaults Windows' Sound settings choose. A
device's number shifts as others connect, so its name is its identity.
Windows gives the wave functions names of 31 characters at most.

How the default microphone is connected comes from its audio endpoint
(MMDevice), found through the wave device's own endpoint ID so that it is the
same device the wave mapper opens. The endpoint's enumerator names the bus its
driver sits on: "USB", "HDAUDIO", "ROOT" for a virtual device, and a name
starting "BTH" for every Bluetooth one (BTHENUM, BTHHFENUM for the hands-free
profile a headset's microphone uses, BTHLEDEVICE for LE Audio). Its form factor
says whether it is a headset's, and its container is the physical device it is
part of, shared by a headset's microphone and earphones."""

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
_VT_UI4 = 19
_VT_LPWSTR = 31
_VT_CLSID = 72
_CLSID_MM_DEVICE_ENUMERATOR = "{BCDE0395-E52F-467C-8E3D-C4579291692E}"
_IID_IMM_DEVICE_ENUMERATOR = "{A95664D2-9614-4F35-A746-DE8DB63617E6}"
# PKEY_Device_EnumeratorName.
_ENUMERATOR_NAME = ("{A45C254E-DF1C-4EFD-8020-67D146A850E0}", 24)
# PKEY_AudioEndpoint_FormFactor, an EndpointFormFactor.
_FORM_FACTOR = ("{1DA5D803-D492-4EDD-8C23-E0C0FFEE7F0E}", 0)
_HEADSET = 5
# PKEY_Device_ContainerId.
_CONTAINER = ("{8C7ED206-3F8A-4827-B3AB-AE9E1FAEFC6C}", 2)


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
_QUERY = ctypes.WINFUNCTYPE(
    wintypes.UINT, c_void_p, wintypes.UINT, c_void_p, ctypes.c_size_t)
_wave_in_query = _QUERY(("waveInMessage", _winmm))
_wave_out_query = _QUERY(("waveOutMessage", _winmm))


class _PropertyKey(ctypes.Structure):
    _fields_ = [("fmtid", Guid), ("pid", wintypes.DWORD)]


class _PropVariant(ctypes.Structure):
    # The union is 16 bytes on 64-bit Windows; only its first 8 are read.
    _fields_ = [("vt", wintypes.USHORT), ("reserved1", wintypes.WORD),
                ("reserved2", wintypes.WORD), ("reserved3", wintypes.WORD),
                ("pointer", c_void_p), ("padding", ctypes.c_ubyte * 8)]


def defaults():
    return (_preferred(_winmm.waveInMessage, _winmm.waveInGetDevCapsW,
                       _InCaps),
            _preferred(_winmm.waveOutMessage, _winmm.waveOutGetDevCapsW,
                       _OutCaps))


def input_is_bluetooth():
    enumerator, = _properties(_winmm.waveInMessage, _wave_in_query,
                              _ENUMERATOR_NAME)
    return None if enumerator is None else is_bluetooth_bus(enumerator)


def input_is_wired_headset():
    enumerator, form, container = _properties(
        _winmm.waveInMessage, _wave_in_query,
        _ENUMERATOR_NAME, _FORM_FACTOR, _CONTAINER)
    if enumerator is None or form is None:
        return None
    if form != _HEADSET or is_bluetooth_bus(enumerator):
        return False
    output, = _properties(_winmm.waveOutMessage, _wave_out_query, _CONTAINER)
    if container is None or output is None:
        return None
    return container == output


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


def _endpoint_id(device, query):
    """The MMDevice endpoint ID of wave device number `device`. A device
    number stands in for the handle these messages take."""
    size = wintypes.ULONG()
    if query(device, _DRV_QUERYFUNCTIONINSTANCEIDSIZE,
             ctypes.addressof(size), 0) or not size.value:
        return None
    buffer = ctypes.create_unicode_buffer(size.value // 2)
    if query(device, _DRV_QUERYFUNCTIONINSTANCEID,
             ctypes.addressof(buffer), size.value):
        return None
    return buffer.value or None


def _call(com, index, argtypes, *args):
    # c_long rather than HRESULT, so `Interface.call` raises ComError.
    com.call(index, ctypes.WINFUNCTYPE(c_long, c_void_p, *argtypes), *args)


def _properties(message, query, *keys):
    """The value of each of `keys` for the default device `message` and
    `query` reach, None for any Windows will not give. Callable from any
    thread: one already in a COM apartment keeps it."""
    unknown = [None] * len(keys)
    device = _preferred_device(message)
    endpoint = None if device is None else _endpoint_id(device, query)
    if endpoint is None:
        return unknown
    started = _ole32.CoInitializeEx(None, _COINIT_MULTITHREADED)
    held = []
    try:
        out = c_void_p()
        if _ole32.CoCreateInstance(
                byref(guid(_CLSID_MM_DEVICE_ENUMERATOR)), None, _CLSCTX_ALL,
                byref(guid(_IID_IMM_DEVICE_ENUMERATOR)), byref(out)):
            return unknown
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
        return [_value(store, *key) for key in keys]
    except OSError:
        return unknown
    finally:
        for com in reversed(held):
            com.release()
        # S_OK or S_FALSE: this call joined the thread to COM, so it leaves.
        if started in (0, 1):
            _ole32.CoUninitialize()


def _value(store, fmtid, pid):
    """One property from an IPropertyStore: text, a number, or a GUID's
    bytes. None if it is not set."""
    key, value = _PropertyKey(guid(fmtid), pid), _PropVariant()
    # IPropertyStore::GetValue.
    _call(store, 5, [POINTER(_PropertyKey), POINTER(_PropVariant)],
          byref(key), byref(value))
    try:
        if value.vt == _VT_UI4:
            return (value.pointer or 0) & 0xFFFFFFFF
        if not value.pointer:
            return None
        if value.vt == _VT_LPWSTR:
            return ctypes.wstring_at(value.pointer)
        if value.vt == _VT_CLSID:
            return ctypes.string_at(value.pointer, ctypes.sizeof(Guid))
        return None
    finally:
        _ole32.PropVariantClear(byref(value))
