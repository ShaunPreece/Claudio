"""macOS's default sound devices (`sound_devices`), read from Core Audio. A
device's UID is its identity: the AudioObjectID it is read through can be
handed to another device once it disconnects."""

import ctypes

from .core_audio import SYSTEM_OBJECT, fourcc, read, read_text


_DEFAULT_INPUT = fourcc("dIn ")
_DEFAULT_OUTPUT = fourcc("dOut")
_UID = fourcc("uid ")
_NAME = fourcc("lnam")
_TRANSPORT = fourcc("tran")
# Classic Bluetooth and Bluetooth Low Energy (AirPods report the first).
_BLUETOOTH = {fourcc("blue"), fourcc("blea")}


def defaults():
    return _device(_DEFAULT_INPUT), _device(_DEFAULT_OUTPUT)


def input_is_bluetooth():
    device = read(SYSTEM_OBJECT, _DEFAULT_INPUT, ctypes.c_uint32)
    if not device:
        return None
    transport = read(device, _TRANSPORT, ctypes.c_uint32)
    return None if transport is None else transport in _BLUETOOTH


def input_is_wired_headset():
    """Not known: Core Audio is not asked, as whether a USB headset's sound
    drops out on a Mac has not been measured."""
    return None


def _device(selector):
    device = read(SYSTEM_OBJECT, selector, ctypes.c_uint32)
    if not device:
        return None
    name = read_text(device, _NAME) or ""
    return read_text(device, _UID) or str(device), name
