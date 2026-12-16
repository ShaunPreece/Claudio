"""Windows' conversation control (`ui.chat_control`): a rich edit, loaded as
one RTF document (`chat.rtf`) in a single EM_SETTEXTEX."""

import ctypes
from ctypes import wintypes

from chat import rtf


_EM_SETTEXTEX = 0x0400 + 97
_ST_DEFAULT = 0
_ST_SELECTION = 2
_CP_ACP = 0

_EM_SETCHARFORMAT = 0x0400 + 68
_EM_GETEVENTMASK = 0x0400 + 59
_EM_SETEVENTMASK = 0x0400 + 69
_SCF_SELECTION = 1
_CFM_LINK = _CFE_LINK = 0x20
_ENM_LINK = 0x04000000


class _SETTEXTEX(ctypes.Structure):
    _fields_ = [("flags", wintypes.DWORD), ("codepage", wintypes.UINT)]


class _CHARFORMAT2W(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwMask", wintypes.DWORD),
                ("dwEffects", wintypes.DWORD), ("yHeight", wintypes.LONG),
                ("yOffset", wintypes.LONG), ("crTextColor", wintypes.DWORD),
                ("bCharSet", wintypes.BYTE), ("bPitchAndFamily", wintypes.BYTE),
                ("szFaceName", wintypes.WCHAR * 32), ("wWeight", wintypes.WORD),
                ("sSpacing", ctypes.c_short), ("crBackColor", wintypes.DWORD),
                ("lcid", wintypes.LCID), ("dwReserved", wintypes.DWORD),
                ("sStyle", ctypes.c_short), ("wKerning", wintypes.WORD),
                ("bUnderlineType", wintypes.BYTE), ("bAnimation", wintypes.BYTE),
                ("bRevAuthor", wintypes.BYTE), ("bUnderlineColor", wintypes.BYTE)]


_send = ctypes.WinDLL("user32", use_last_error=True).SendMessageW
_send.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
_send.restype = ctypes.c_ssize_t


def load(hwnd, document, selection=False):
    """Replace a rich edit's whole text, or with `selection` its selection,
    with the RTF `document`, which is pure ASCII (`chat.rtf`)."""
    info = _SETTEXTEX(_ST_SELECTION if selection else _ST_DEFAULT, _CP_ACP)
    data = ctypes.create_string_buffer(document.encode("ascii"))
    _send(hwnd, _EM_SETTEXTEX, ctypes.addressof(info), ctypes.addressof(data))


def prepare(chat):
    """Rich edit raises EN_LINK only when asked, and wx asks only for
    wxTE_AUTO_URL, which would also turn every address in tool output into a
    link the model knows nothing about."""
    hwnd = chat.GetHandle()
    _send(hwnd, _EM_SETEVENTMASK, 0,
          _send(hwnd, _EM_GETEVENTMASK, 0, 0) | _ENM_LINK)


def _link_effect(chat, anchors):
    """Rich edit's link effect, which RTF has no control word for. Selection
    based, so the caller restores the selection."""
    fmt = _CHARFORMAT2W()
    fmt.cbSize = ctypes.sizeof(_CHARFORMAT2W)
    fmt.dwMask = _CFM_LINK
    fmt.dwEffects = _CFE_LINK
    hwnd = chat.GetHandle()
    for anchor in anchors:
        chat.SetSelection(anchor.start, anchor.end)
        _send(hwnd, _EM_SETCHARFORMAT, _SCF_SELECTION, ctypes.addressof(fmt))


def replace(chat, runs, face, points, colours, links):
    load(chat.GetHandle(), rtf.document(runs, face, points, colours))
    _link_effect(chat, links)


def append(chat, runs, face, points, colours, links):
    was = chat.GetSelection()
    start = chat.GetLastPosition()
    chat.SetSelection(start, start)
    load(chat.GetHandle(), rtf.document(runs, face, points, colours),
         selection=True)
    _link_effect(chat, links)
    chat.SetSelection(*was)


def empty_sent(box, fresh):
    box.SetValue("")
    return box


def text_at(chat, start, end):
    return chat.GetRange(start, end)


def running_readers():
    from .selfdrive.apps import processes_running

    running = processes_running({"narrator.exe", "jfw.exe"})
    return {name for exe, name in (("narrator.exe", "narrator"),
                                   ("jfw.exe", "jaws")) if exe in running}


def first_responder(window):
    """None: wx's focus is the system's on Windows."""
    return None
