"""Borrowing the clipboard to paste text, and giving the user's back intact.

  - EVERY FORMAT IS KEPT, not just text. A clipboard holding an image or a file
    list is otherwise wiped by the paste and never comes back.
  - WHAT IS PASTED STAYS OUT OF CLIPBOARD HISTORY AND THE CLOUD. Windows+V
    history and cloud sync record every copy, and typed text can be a password.
    The restore is kept out too, so history does not gain a duplicate of what
    the user had already copied.
  - THE CLIPBOARD CAN BE BUSY. Another process holding it open makes
    OpenClipboard fail, so it is retried briefly before giving up. A target's
    paste makes no such retry: a standard Edit control pastes nothing, without
    a word, when it lands while somebody else has the clipboard open.
"""

import ctypes
import time
from ctypes import wintypes

from applog import log as _log
from selfdrive.channel import ChannelError


_user32 = ctypes.WinDLL("user32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

_user32.OpenClipboard.argtypes = [wintypes.HWND]
_user32.OpenClipboard.restype = wintypes.BOOL
_user32.CloseClipboard.restype = wintypes.BOOL
_user32.EmptyClipboard.restype = wintypes.BOOL
_user32.EnumClipboardFormats.argtypes = [wintypes.UINT]
_user32.EnumClipboardFormats.restype = wintypes.UINT
_user32.GetClipboardData.argtypes = [wintypes.UINT]
_user32.GetClipboardData.restype = wintypes.HANDLE
_user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
_user32.SetClipboardData.restype = wintypes.HANDLE
_user32.RegisterClipboardFormatW.argtypes = [wintypes.LPCWSTR]
_user32.RegisterClipboardFormatW.restype = wintypes.UINT
_kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
_kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
_kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
_kernel32.GlobalFree.restype = wintypes.HGLOBAL
_kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
_kernel32.GlobalLock.restype = ctypes.c_void_p
_kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
_kernel32.GlobalUnlock.restype = wintypes.BOOL
_kernel32.GlobalSize.argtypes = [wintypes.HGLOBAL]
_kernel32.GlobalSize.restype = ctypes.c_size_t

_GMEM_MOVEABLE = 0x0002
CF_UNICODETEXT = 13

# Formats whose data is a GDI or private handle rather than global memory, so
# it cannot be copied as bytes. Each has a memory twin Windows synthesises and
# lists alongside it (CF_DIB for CF_BITMAP, for instance), which is kept.
_HANDLE_FORMATS = frozenset((2, 3, 9, 14, 0x80, 0x82, 0x83, 0x8E))
_PRIVATE_FIRST, _PRIVATE_LAST = 0x0200, 0x03FF

_OPEN_TRIES = 10
_OPEN_PAUSE = 0.05
# Putting the user's clipboard back waits longer than taking it: the paste has
# been sent by then, so nothing waits on it, and giving up loses what they had
# copied.
_RESTORE_TRIES = 60

# Every change to the clipboard is read at once by whatever listens for one,
# each holding it open for about a millisecond: measured at 2 ms for NVDA and
# 10 to 16 ms for Explorer. A paste landing while one holds it pastes nothing
# into a standard Edit, silently. The clipboard service reads it again at about
# 210 ms, which is not waited out (see `native._paste_missed`).
_READERS_DONE_WITHIN = 0.05


def _marker(name):
    return _user32.RegisterClipboardFormatW(name)


def _open(tries=_OPEN_TRIES):
    for _ in range(tries):
        if _user32.OpenClipboard(None):
            return
        time.sleep(_OPEN_PAUSE)
    raise ChannelError(
        "Nothing was typed: another program is holding the clipboard, which "
        "long text is pasted through. Try again in a moment.")


def _copyable(fmt):
    return (fmt not in _HANDLE_FORMATS
            and not _PRIVATE_FIRST <= fmt <= _PRIVATE_LAST)


def _read_handle(handle):
    size = _kernel32.GlobalSize(handle)
    pointer = _kernel32.GlobalLock(handle)
    if not pointer:
        return None
    try:
        return ctypes.string_at(pointer, size)
    finally:
        _kernel32.GlobalUnlock(handle)


def _put(fmt, data):
    """Hand `data` to the open clipboard as `fmt`. The clipboard owns the
    memory once SetClipboardData succeeds; until then it is ours to free."""
    handle = _kernel32.GlobalAlloc(_GMEM_MOVEABLE, max(1, len(data)))
    if not handle:
        return False
    pointer = _kernel32.GlobalLock(handle)
    if not pointer:
        _kernel32.GlobalFree(handle)
        return False
    ctypes.memmove(pointer, data, len(data))
    _kernel32.GlobalUnlock(handle)
    if not _user32.SetClipboardData(fmt, handle):
        _kernel32.GlobalFree(handle)
        return False
    return True


def _keep_out_of_history(monitors_too):
    """Mark what is on the open clipboard as not for history or the cloud.
    `monitors_too` also hides it from clipboard managers."""
    no = (0).to_bytes(4, "little")
    _put(_marker("CanIncludeInClipboardHistory"), no)
    _put(_marker("CanUploadToCloudClipboard"), no)
    if monitors_too:
        _put(_marker("ExcludeClipboardContentFromMonitorProcessing"), b"\0")


class Borrowed:
    """The user's clipboard, saved, with `text` put on it in its place.

    Use as a context manager around the paste: leaving it puts every format
    the user had back, or leaves the clipboard empty if it was, whatever
    happened in between. Only a clipboard still held by another program on
    leaving keeps the pasted text, and `restored` is then False, for the step
    to tell the user.
    """

    def __init__(self, text):
        self._text = text
        self._saved = []
        self.restored = None

    def __enter__(self):
        _open()
        try:
            fmt = _user32.EnumClipboardFormats(0)
            while fmt:
                if _copyable(fmt):
                    handle = _user32.GetClipboardData(fmt)
                    data = _read_handle(handle) if handle else None
                    if data is not None:
                        self._saved.append((fmt, data))
                fmt = _user32.EnumClipboardFormats(fmt)
            _user32.EmptyClipboard()
            if not _put(CF_UNICODETEXT,
                        (self._text + "\0").encode("utf-16-le")):
                # Raised out of __enter__, so __exit__ never runs: the user's
                # clipboard, already emptied, is put back here instead.
                self._restore()
                raise ChannelError("Nothing was typed: the text could not be "
                                   "put on the clipboard to paste it.")
            _keep_out_of_history(monitors_too=True)
        finally:
            _user32.CloseClipboard()
        # The paste is sent once the readers have had their look, so it does
        # not land while one of them holds the clipboard.
        time.sleep(_READERS_DONE_WITHIN)
        return self

    def __exit__(self, *_exc):
        # NOT RAISED: the paste has been sent by now, and an error here would
        # report a step that happened as one that was refused.
        try:
            _open(_RESTORE_TRIES)
        except ChannelError:
            _log("clipboard: busy, so the user's clipboard was not put back")
            self.restored = False
            return False
        try:
            self._restore()
        finally:
            _user32.CloseClipboard()
        self.restored = True
        return False

    def _restore(self):
        """Put the saved formats back on the clipboard, which is open."""
        _user32.EmptyClipboard()
        lost = [fmt for fmt, data in self._saved if not _put(fmt, data)]
        if lost:
            _log(f"clipboard: formats not put back: {lost}")
        if self._saved:
            _keep_out_of_history(monitors_too=False)
