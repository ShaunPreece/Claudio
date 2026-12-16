"""Reading Core Audio's object properties through ctypes:
AudioObjectGetPropertyData, which PyObjC's CoreAudio wrapper cannot call with
a typed result."""

import ctypes
import ctypes.util

import objc


_CA = ctypes.CDLL(ctypes.util.find_library("CoreAudio"))
_CF = ctypes.CDLL(ctypes.util.find_library("CoreFoundation"))


def fourcc(code):
    return int.from_bytes(code.encode(), "big")


class _Address(ctypes.Structure):
    _fields_ = [("selector", ctypes.c_uint32), ("scope", ctypes.c_uint32),
                ("element", ctypes.c_uint32)]


SYSTEM_OBJECT = 1
_GLOBAL = fourcc("glob")

_CA.AudioObjectGetPropertyData.argtypes = [
    ctypes.c_uint32, ctypes.POINTER(_Address), ctypes.c_uint32,
    ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32), ctypes.c_void_p]
_CA.AudioObjectGetPropertyData.restype = ctypes.c_int32
_CF.CFRelease.argtypes = [ctypes.c_void_p]


def read(obj, selector, ctype, qualifier=None):
    """The property's value, or None if Core Audio refused."""
    address = _Address(selector, _GLOBAL, 0)
    value = ctype()
    size = ctypes.c_uint32(ctypes.sizeof(value))
    if qualifier is None:
        q_size, q_ptr = 0, None
    else:
        q_size, q_ptr = ctypes.sizeof(qualifier), ctypes.byref(qualifier)
    status = _CA.AudioObjectGetPropertyData(
        obj, ctypes.byref(address), q_size, q_ptr, ctypes.byref(size),
        ctypes.byref(value))
    return value.value if status == 0 else None


def read_text(obj, selector):
    """A CFString property as str, or None. Core Audio hands over a string
    the caller owns, so it is released here once copied."""
    ref = read(obj, selector, ctypes.c_void_p)
    if not ref:
        return None
    try:
        return str(objc.objc_object(c_void_p=ref))
    finally:
        _CF.CFRelease(ref)
