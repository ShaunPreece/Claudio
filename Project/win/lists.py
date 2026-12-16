"""Windows' list box and dropdown (`ui.lists`).

A CLASSIC LIST OR DROPDOWN ONLY NOTIFIES ITS PARENT OF A SELECTION THE USER
MAKES WITH THE KEYBOARD OR THE MOUSE. UI Automation's SelectionItem.Select
(Self Drive, Voice Access) goes through Windows' proxy for these controls,
which moves the selection by sending LB_SETCURSEL from its own thread: the
quiet message a program uses on its own controls. No LBN_SELCHANGE or
CBN_SELCHANGE follows, so wx raises no EVT_LISTBOX or EVT_CHOICE and the
dialog's details and buttons stay on the previous item. These classes watch
for those messages through window subclasses and raise the event themselves,
so a dialog needs no handling of its own.

The test is InSendMessage, true only for a message sent from another thread.
wx's own SetSelection sends from the GUI thread, so it still raises no event,
as wx documents.

Measured against Windows 11 26300: the proxy sends LB_SETCURSEL twice for one
Select, and only the first changes anything. In a dropdown it sends it to the
drop-down list (the ComboLBox), never CB_SETCURSEL to the combo, and closing
the list afterwards sends the parent only CBN_SELENDCANCEL and CBN_CLOSEUP.
"""

import ctypes
from ctypes import wintypes

import wx

from applog import log
from win import subclass


_LIST_SELECTING = frozenset({
    0x0186,  # LB_SETCURSEL
    0x0185,  # LB_SETSEL
    0x019B,  # LB_SELITEMRANGE
    0x0183,  # LB_SELITEMRANGEEX
})
_COMBO_SELECTING = frozenset({
    0x014E,  # CB_SETCURSEL
    0x014D,  # CB_SELECTSTRING
})
_CB_GETDROPPEDSTATE = 0x0157
_WM_COMMAND = 0x0111
_CBN_CLOSEUP, _CBN_SELENDOK = 8, 9


class _COMBOBOXINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcItem", wintypes.RECT),
                ("rcButton", wintypes.RECT), ("stateButton", wintypes.DWORD),
                ("hwndCombo", wintypes.HWND), ("hwndItem", wintypes.HWND),
                ("hwndList", wintypes.HWND)]


_user32 = ctypes.WinDLL("user32")
_user32.InSendMessage.restype = wintypes.BOOL
_user32.GetComboBoxInfo.argtypes = (wintypes.HWND, ctypes.POINTER(_COMBOBOXINFO))
_user32.GetComboBoxInfo.restype = wintypes.BOOL
_user32.GetParent.argtypes = (wintypes.HWND,)
_user32.GetParent.restype = wintypes.HWND
_user32.SendMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
_user32.SendMessageW.restype = subclass.LRESULT


class ListBox(wx.ListBox):
    """wx.ListBox whose EVT_LISTBOX also fires for a selection made through
    an accessibility API."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        hwnd = self.GetHandle()
        _watcher().attach(hwnd, hwnd, self._on_list_message)

    def _on_list_message(self, msg, call):
        if msg not in _LIST_SELECTING or not _user32.InSendMessage():
            return None
        before = set(self.GetSelections())
        result = call()
        after = set(self.GetSelections())
        if after != before:
            if self.HasMultipleSelection():
                index = min(after ^ before)
            else:
                index = min(after) if after else wx.NOT_FOUND
            _post(self, wx.wxEVT_LISTBOX, index)
        return result


class Choice(wx.Choice):
    """wx.Choice whose EVT_CHOICE also fires for an item chosen through an
    accessibility API.

    WHILE THE LIST IS OPEN THE EVENT WAITS FOR IT TO CLOSE. wx raises
    EVT_CHOICE for the keyboard and the mouse only as the list closes, and
    until then answers GetSelection with the item chosen before it opened, so
    a handler run earlier would read the old item. A close that accepts the
    item (CBN_SELENDOK: Enter, a click) is announced by wx itself; the close
    that follows an accessibility tool's choice is a cancel, which wx leaves
    silent although the new item stays chosen, so that one is raised here."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # The item chosen before an accessibility tool changed it while the
        # list was open, or None when nothing is waiting for the close.
        self._chosen_before = None
        self._inside = False
        combo = self.GetHandle()
        watcher = _watcher()
        watcher.attach(combo, combo, self._on_combo_message(_COMBO_SELECTING))
        info = _COMBOBOXINFO(cbSize=ctypes.sizeof(_COMBOBOXINFO))
        if _user32.GetComboBoxInfo(combo, ctypes.byref(info)) and info.hwndList:
            watcher.attach(info.hwndList, combo,
                           self._on_combo_message(_LIST_SELECTING))
        parent = _user32.GetParent(combo)
        if parent:
            watcher.attach(parent, combo, self._on_parent_message, watch_only=True)

    def _on_combo_message(self, messages):
        def on_message(msg, call):
            # CB_SETCURSEL passes LB_SETCURSEL on to the drop-down list, and
            # InSendMessage stays true for that nested message too.
            if (msg not in messages or self._inside
                    or not _user32.InSendMessage()):
                return None
            before = self.GetCurrentSelection()
            self._inside = True
            try:
                result = call()
            finally:
                self._inside = False
            if self.GetCurrentSelection() != before:
                if _dropped(self.GetHandle()):
                    if self._chosen_before is None:
                        self._chosen_before = before
                else:
                    _post(self, wx.wxEVT_CHOICE, self.GetCurrentSelection())
            return result
        return on_message

    def _on_parent_message(self, msg, wparam, lparam):
        """The combo's notifications, seen before wx handles them."""
        if (msg != _WM_COMMAND or lparam != self.GetHandle()
                or self._chosen_before is None):
            return
        code = (wparam >> 16) & 0xFFFF
        if code == _CBN_SELENDOK:
            self._chosen_before = None
        elif code == _CBN_CLOSEUP:
            before, self._chosen_before = self._chosen_before, None
            if self.GetCurrentSelection() != before:
                _post(self, wx.wxEVT_CHOICE, self.GetCurrentSelection())


def _dropped(combo):
    return bool(_user32.SendMessageW(combo, _CB_GETDROPPEDSTATE, 0, 0))


def _post(control, event_type, index):
    """Raise the control's change event as a keyboard selection would.

    Posted rather than processed: the sender is blocked until its message
    returns, and the dialog's handler has no reason to hold it."""
    event = wx.CommandEvent(event_type, control.GetId())
    event.SetEventObject(control)
    event.SetInt(index)
    if index != wx.NOT_FOUND:
        event.SetString(control.GetString(index))
    wx.PostEvent(control.GetEventHandler(), event)


class _Watcher:
    """One subclass procedure for every watched window, kept for the life of
    the process, since Windows calls it for as long as any is open.

    Each window holds hooks, each owned by the control it serves. A hook on
    the control's own windows takes (msg, call), where `call` runs the
    window's own handling and returns its result, and returns that result or
    None to pass the message on. A watch-only hook, as on a parent, takes
    (msg, wparam, lparam). A control's hooks go when its window does,
    including those on a parent that outlives it."""

    def __init__(self):
        self._comctl = subclass.comctl32()
        self._proc = subclass.SUBCLASSPROC(self._on_message)
        self._hooks = {}
        self._logged = set()

    def attach(self, hwnd, owner, hook, watch_only=False):
        hooks = self._hooks.setdefault(hwnd, [])
        if not hooks:
            self._comctl.SetWindowSubclass(hwnd, self._proc, 0, 0)
        hooks.append((owner, hook, watch_only))

    def _forget(self, hwnd):
        self._hooks.pop(hwnd, None)
        self._comctl.RemoveWindowSubclass(hwnd, self._proc, 0)
        for other, hooks in list(self._hooks.items()):
            hooks[:] = [entry for entry in hooks if entry[0] != hwnd]
            if not hooks:
                self._hooks.pop(other)
                self._comctl.RemoveWindowSubclass(other, self._proc, 0)

    def _on_message(self, hwnd, msg, wparam, lparam, _id, _ref):
        # The window's own handling runs at most once, even if a hook fails
        # after running it.
        done = []

        def call():
            done.append(self._comctl.DefSubclassProc(hwnd, msg, wparam, lparam))
            return done[0]

        try:
            if msg == subclass.WM_NCDESTROY:
                self._forget(hwnd)
            else:
                for _owner, hook, watch_only in list(self._hooks.get(hwnd, ())):
                    if watch_only:
                        hook(msg, wparam, lparam)
                    elif hook(msg, call) is not None:
                        return done[0]
        except Exception as exc:  # an exception cannot cross back into Windows
            line = f"lists: {type(exc).__name__}: {exc}"
            if line not in self._logged:
                self._logged.add(line)
                log(line)
        return done[0] if done else call()


_the_watcher = None


def _watcher():
    global _the_watcher
    if _the_watcher is None:
        _the_watcher = _Watcher()
    return _the_watcher
