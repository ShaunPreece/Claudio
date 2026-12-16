"""A COM interface pointer called through ctypes, for the UI Automation and audio
session calls. Windows only.
"""

import ctypes
from ctypes import POINTER, c_void_p


S_OK = 0
_RELEASE = 2


class ComError(OSError):
    """A COM call failed, or returned a null interface."""


class Interface:
    """A COM pointer and its vtable. Calls go through the vtable by IDL index.

    `error` is the exception a failed call raises, so each caller keeps its
    own: UI Automation raises its `UiaError`.
    """

    error = ComError

    def __init__(self, pointer):
        if not pointer:
            raise self.error("null interface pointer")
        self._ptr = c_void_p(pointer)
        self._vtable = ctypes.cast(
            ctypes.cast(self._ptr, POINTER(c_void_p))[0], POINTER(c_void_p)
        )

    def call(self, index, proto, *args):
        function = proto(self._vtable[index])
        result = function(self._ptr, *args)
        if result != S_OK:
            raise self.error(f"COM call {index} failed: 0x{result & 0xFFFFFFFF:08x}")

    def release(self):
        if self._ptr:
            proto = ctypes.WINFUNCTYPE(ctypes.c_ulong, c_void_p)
            proto(self._vtable[_RELEASE])(self._ptr)
            self._ptr = None
