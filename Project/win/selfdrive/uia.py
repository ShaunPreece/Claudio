"""Reading a window through UI Automation, and acting on what is found there.

What it gives a run:

  - A CONTROL HAS A NAME. "the Play button" rather than "640, 480", and the name
    is the whole announcement as far as the user is concerned.
  - IT CAN ACT WITHOUT THE KEYBOARD. The acting patterns work with no focus, no
    coordinates and no screen-reader reading mode in the way. A single letter
    sent to a browser is swallowed by NVDA browse mode, the JAWS virtual cursor
    or Narrator scan mode; an invoke is not.
  - ONE MECHANISM FOR A WEB PAGE AND A NATIVE APP. Chromium exposes its
    document through UIA.

Written against the COM interface directly, so the install needs nothing beyond
what Windows has. EVERY VTABLE INDEX MUST MATCH THE IDL: a wrong slot calls a
different method and returns plausible nonsense rather than an error.

UIA2 IS NEVER TOUCHED FROM THIS PROCESS. One call through the old managed
client blinds the UIA3 client for the life of the process, on every window, and
the symptom is a tree full of unnamed panes rather than an error.
"""

import contextlib
import ctypes
import re
import threading
import time
from ctypes import POINTER, byref, c_int, c_void_p, c_wchar_p, wintypes

from applog import log
from selfdrive.reading import (
    CONTROL_TEXT_LIMIT,
    CUT_SHORT,
    SEARCHED_TEXT,
    MOST_LISTED,
    Control,
    Controls,
    Scope,
    WindowText,
    same_control,
    shortened,
)
from win import com as win_com
from win.guid import guid

from . import windows


_ole32 = ctypes.windll.ole32
_oleaut32 = ctypes.windll.oleaut32
_user32 = ctypes.WinDLL("user32")
_user32.ClientToScreen.argtypes = (wintypes.HWND, POINTER(wintypes.POINT))
_user32.GetClientRect.argtypes = (wintypes.HWND, POINTER(wintypes.RECT))
_user32.GetClassNameW.argtypes = (wintypes.HWND, wintypes.LPWSTR, c_int)
_user32.SendMessageTimeoutW.argtypes = (
    wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
    wintypes.UINT, wintypes.UINT, POINTER(ctypes.c_size_t))
_user32.GetWindowLongW.argtypes = (wintypes.HWND, c_int)
_user32.GetAncestor.argtypes = (wintypes.HWND, wintypes.UINT)
_user32.GetAncestor.restype = wintypes.HWND

CLSCTX_INPROC_SERVER = 1
COINIT_APARTMENTTHREADED = 0x2
S_OK = 0

# TreeScope. Descendants is everything below the element, which is what reading
# a window means.
TREE_CHILDREN = 0x02
TREE_DESCENDANTS = 0x04

# Pattern ids (UIA_PatternIds). INVOKE IS NOT ENOUGH ON ITS OWN: an option in a
# list, a checkbox and a slider each answer a different pattern and do nothing
# when invoked. On a native <select> in Chromium, Invoke on an option reports
# success and the page does not change.
PATTERN_INVOKE = 10000
PATTERN_VALUE = 10002
PATTERN_RANGE_VALUE = 10003
PATTERN_EXPAND_COLLAPSE = 10005
PATTERN_SELECTION_ITEM = 10010
PATTERN_TABLE_ITEM = 10013
PATTERN_TEXT = 10014
PATTERN_TOGGLE = 10015
PATTERN_LEGACY = 10018

_TEXT_UNIT_LINE = 3

class _Action:
    """One acting call on a pattern, and how its outcome is judged.

    `call_slot` is the pattern method, `state_slot` the state property that
    proves it. `goal` is the state it is ASKED to end in, or None where either
    state is a legitimate end (a toggle), so there is none to be "already at".
    `must_change` marks a state that HAS to move if the command arrived, so an
    unmoved one is proof the command was lost and doing it again is right.
    SELECTION DOES NOT: a web table cell or list item can be selected perfectly
    well and still answer "not selected" for ever, because the page never
    marked it selectable (a `td` with no aria-selected). Read as a refusal,
    that silence tells the caller to repeat a step that has worked, for ever.
    The verb is what was attempted; the words are what the control says about
    ITSELF, which is the only part that is evidence."""

    __slots__ = ("pattern_id", "call_slot", "state_slot", "goal", "must_change",
                 "verb", "words")

    def __init__(self, pattern_id, call_slot, state_slot, goal, must_change,
                 verb, words):
        self.pattern_id = pattern_id
        self.call_slot = call_slot
        self.state_slot = state_slot
        self.goal = goal
        self.must_change = must_change
        self.verb = verb
        self.words = words


_OPEN_WORDS = {0: "closed", 1: "open", 2: "partly open"}
# Slots: SelectionItem's Select is 3, then AddToSelection, RemoveFromSelection
# and get_CurrentIsSelected (6). Toggle's Toggle is 3 and its state 4.
# ExpandCollapse's Expand is 3, Collapse 4 and its state 5.
SELECT = _Action(PATTERN_SELECTION_ITEM, 3, 6, 1, False, "chose",
                 {0: "not selected", 1: "selected"})
TOGGLE = _Action(PATTERN_TOGGLE, 3, 4, None, True, "pressed",
                 {0: "off", 1: "on", 2: "partly set"})
EXPAND = _Action(PATTERN_EXPAND_COLLAPSE, 3, 5, 1, True, "opened", _OPEN_WORDS)
COLLAPSE = _Action(PATTERN_EXPAND_COLLAPSE, 4, 5, 0, True, "closed", _OPEN_WORDS)

# ExpandCollapseState values that count as open: Expanded and
# PartiallyExpanded.
_OPEN_STATES = (1, 2)
# ExpandCollapseState LeafNode: the pattern is there but there is nothing to
# open.
_LEAF_NODE = 3

# How long a control is given to agree that it changed, and how often it is
# asked. A SINGLE READING CANNOT TELL A SLOW COMMAND FROM A DROPPED ONE:
# in AccessCaster a mute takes 125 ms to read back as toggled, while a second
# command sent straight after it can be dropped and still not have landed five
# seconds later. Changed is proof; unchanged after the budget is the one
# case where doing it again is right.
_SETTLE_FOR = 3.0
_SETTLE_POLL = 0.05

# Control types worth naming out loud. Anything not here is described by its
# localised control type, which UIA provides in the user's own language.
CONTROL_TYPES = {
    50000: "button", 50002: "checkbox", 50003: "combo box", 50004: "edit",
    50005: "link", 50006: "image", 50007: "list item", 50008: "list",
    50009: "menu", 50010: "menu bar", 50011: "menu item", 50012: "progress bar",
    50013: "radio button", 50015: "slider", 50016: "spinner",
    50017: "status bar", 50018: "tab", 50019: "tab item", 50020: "text",
    50021: "toolbar", 50023: "tree", 50024: "tree item", 50025: "custom",
    50026: "group", 50028: "data grid", 50029: "data item", 50030: "document",
    50031: "split button",
    50032: "window", 50033: "pane", 50034: "header", 50036: "table",
    50037: "title bar", 50040: "app bar",
}

# Things a user can act on. A web page has thousands of static text nodes, and
# listing them would bury these.
ACTIONABLE = {50000, 50002, 50003, 50004, 50005, 50007, 50011, 50013, 50015,
              50016, 50018, 50019, 50024, 50029, 50031}

CONTROL_EDIT = 50004
CONTROL_IMAGE = 50006
CONTROL_MENU_ITEM = 50011
CONTROL_DOCUMENT = 50030

# What a reading numbers: the actionable controls, and documents. A document
# is where typing goes, Notepad's editor and a web page alike; without them,
# a look at Notepad lists 23 controls with neither the editor nor focus.
NUMBERED = ACTIONABLE | {CONTROL_DOCUMENT}

# Text and status bar: the controls whose words a reading of the window is
# for. THEIR NAME CAN BE A LABEL RATHER THAN THEIR CONTENT. A XAML TextBlock
# given an automation name reports that name, so a status line named "Status"
# answers "Status" however its text changes; only the text pattern has the
# words on screen.
TEXTUAL = {50017, 50020}


CLSID_CUIAUTOMATION = "{FF48DBA4-60EF-4201-AA87-54103EEF594E}"
IID_IUIAUTOMATION = "{30CBE57D-D9D0-452A-AB13-7AC5AC4825EE}"
IID_IUIAUTOMATION_ELEMENT3 = "{8471DF34-AEE0-4A01-A7DE-7DB9AF12C296}"


class _Variant(ctypes.Structure):
    """A VARIANT, 24 bytes on x64: the type, three reserved words, and a
    16 byte union. Only VT_BOOL and VT_I4 are built here."""
    _fields_ = [("vt", ctypes.c_ushort), ("reserved1", ctypes.c_ushort),
                ("reserved2", ctypes.c_ushort), ("reserved3", ctypes.c_ushort),
                ("value", ctypes.c_longlong), ("extra", ctypes.c_longlong)]


_VT_I4 = 3
_VT_BOOL = 11
# UIA_LiveSettingPropertyId: 0 is off, 1 polite, 2 assertive.
PROPERTY_LIVE_SETTING = 30135
_VARIANT_TRUE = -1
# UIA_IsDialogPropertyId, Windows 10 1809 and later.
PROPERTY_IS_DIALOG = 30174


class UiaError(RuntimeError):
    """UI Automation could not answer. Distinct from an empty answer, which is a
    legitimate reading of a window with nothing in it."""


def _take_bstr(out):
    """The text of a BSTR a COM call handed back, freeing it. The caller owns
    every BSTR it is given, an empty one included: a provider may answer an
    empty string with an allocated BSTR rather than NULL, so the pointer is
    tested, not the text."""
    value = out.value or ""
    if ctypes.cast(out, c_void_p).value:
        _oleaut32.SysFreeString(out)
    return value


class _Interface(win_com.Interface):
    """A UI Automation interface, whose failed calls raise UiaError."""

    error = UiaError

    def _try(self, index, proto, *args):
        """Like `call`, but a failure returns False. Used for properties a given
        element does not have.

        OSError must be caught as well as UiaError: `ctypes.HRESULT` as a
        restype makes ctypes raise on a failed call before `call` compares the
        value.
        """
        try:
            self.call(index, proto, *args)
            return True
        except (UiaError, OSError):
            return False


class Acted:
    """What one acting pattern did, and what the control said about itself.

    `applied` is False when the element does not answer that pattern at all.
    `was` and `now` are its own state either side of the call, or None where
    there was no state to compare. The `_Action` lets a caller in doubt ask
    again from a fresh reading of the tree.
    """

    __slots__ = ("applied", "was", "now", "action")

    def __init__(self, applied, was=None, now=None, action=None):
        self.applied = applied
        self.was = was
        self.now = now
        self.action = action

    @property
    def changed(self):
        return self.now is not None and self.now != self.was


class _Element(_Interface):
    """IUIAutomationElement. Slots from the IDL; do not reorder."""

    SET_FOCUS = 3
    GET_RUNTIME_ID = 4
    FIND_FIRST = 5
    FIND_ALL = 6
    FIND_ALL_BUILD_CACHE = 8
    GET_CURRENT_PATTERN = 16
    GET_CURRENT_PROPERTY_VALUE = 10
    CURRENT_CONTROL_TYPE = 21
    CURRENT_LOCALIZED_CONTROL_TYPE = 22
    CURRENT_NAME = 23
    CURRENT_ACCELERATOR_KEY = 24
    CURRENT_ACCESS_KEY = 25
    CURRENT_HAS_KEYBOARD_FOCUS = 26
    CURRENT_IS_ENABLED = 28
    CURRENT_AUTOMATION_ID = 29
    CURRENT_HELP_TEXT = 31
    CURRENT_IS_PASSWORD = 35
    CURRENT_NATIVE_WINDOW_HANDLE = 36
    CURRENT_IS_OFFSCREEN = 38
    CURRENT_BOUNDING_RECTANGLE = 43
    # The Cached getters repeat the 32 Current ones in the same order.
    CACHED_PROCESS_ID = 52
    CACHED_NAME = 55

    def name(self):
        return self._string(self.CURRENT_NAME)

    def control_type(self):
        return self._int(self.CURRENT_CONTROL_TYPE)

    def localized_type(self):
        """The control type in the user's language, such as "toggle
        switch", which can say more than the control type does."""
        return self._string(self.CURRENT_LOCALIZED_CONTROL_TYPE)

    def is_dialog(self):
        """UIA's IsDialog, False where Windows is too old to have it."""
        out = _Variant()
        proto = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, c_int,
                                   POINTER(_Variant))
        if not self._try(self.GET_CURRENT_PROPERTY_VALUE, proto,
                         PROPERTY_IS_DIALOG, byref(out)):
            return False
        # A VARIANT_BOOL is the union's first 16 bits.
        return out.vt == _VT_BOOL and out.value & 0xFFFF == 0xFFFF

    def headers(self):
        """(row header, column header) names of a table or grid cell, each
        None when there is none, or None when it is not a cell."""
        with self._pattern(PATTERN_TABLE_ITEM) as pattern:
            if pattern is None:
                return None
            # IUIAutomationTableItemPattern: GetCurrentRowHeaderItems, then
            # GetCurrentColumnHeaderItems.
            found = tuple(_first_name(pattern, slot) for slot in (3, 4))
        return found if any(found) else None

    def enabled(self):
        return bool(self._int(self.CURRENT_IS_ENABLED))

    def automation_id(self):
        return self._string(self.CURRENT_AUTOMATION_ID)

    def native_handle(self):
        """The element's own Win32 window, or 0 for one drawn inside another
        window, which is every WinUI and web control."""
        out = c_void_p()
        proto = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, POINTER(c_void_p))
        if not self._try(self.CURRENT_NATIVE_WINDOW_HANDLE, proto, byref(out)):
            return 0
        return out.value or 0

    def offscreen(self):
        return bool(self._int(self.CURRENT_IS_OFFSCREEN))

    def accelerator_key(self):
        return self._string(self.CURRENT_ACCELERATOR_KEY)

    def access_key(self):
        return self._string(self.CURRENT_ACCESS_KEY)

    def has_focus(self):
        return bool(self._int(self.CURRENT_HAS_KEYBOARD_FOCUS))

    def help_text(self):
        return self._string(self.CURRENT_HELP_TEXT)

    def is_password(self):
        return bool(self._int(self.CURRENT_IS_PASSWORD))

    def bounding_rect(self):
        """(left, top, right, bottom) in screen pixels, or None. A
        self-drawing app such as JUCE reports 0,0,0,0 for everything."""
        out = wintypes.RECT()
        proto = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p,
                                   POINTER(wintypes.RECT))
        if not self._try(self.CURRENT_BOUNDING_RECTANGLE, proto, byref(out)):
            return None
        return out.left, out.top, out.right, out.bottom

    def cached_process_id(self):
        return self._int(self.CACHED_PROCESS_ID)

    def cached_name(self):
        return self._string(self.CACHED_NAME)

    def set_focus(self):
        self.call(self.SET_FOCUS, ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p))

    def runtime_id(self):
        """The element's identity as a tuple of ints, or None if it has none.

        The only reliable identity: name, type and position can be shared by
        two genuinely different controls.
        """
        out = c_void_p()
        proto = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, POINTER(c_void_p))
        if not self._try(self.GET_RUNTIME_ID, proto, byref(out)) or not out.value:
            return None
        try:
            low, high = ctypes.c_long(), ctypes.c_long()
            _oleaut32.SafeArrayGetLBound(out, 1, byref(low))
            _oleaut32.SafeArrayGetUBound(out, 1, byref(high))
            values = []
            for i in range(low.value, high.value + 1):
                item = c_int()
                _oleaut32.SafeArrayGetElement(out, byref(ctypes.c_long(i)),
                                              byref(item))
                values.append(item.value)
            return tuple(values)
        finally:
            _oleaut32.SafeArrayDestroy(out)

    def _string(self, slot):
        out = ctypes.c_wchar_p()
        proto = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, POINTER(c_wchar_p))
        if not self._try(slot, proto, byref(out)):
            return ""
        return _take_bstr(out)

    def _int(self, slot):
        out = c_int()
        proto = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, POINTER(c_int))
        if not self._try(slot, proto, byref(out)):
            return 0
        return out.value

    def find_all(self, condition):
        out = c_void_p()
        proto = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, c_int, c_void_p,
                                   POINTER(c_void_p))
        self.call(self.FIND_ALL, proto, TREE_DESCENDANTS, condition, byref(out))
        return _ElementArray(out.value)

    def find_all_raw(self, condition):
        """`find_all` over the raw view. FindAll searches only the control
        view, which leaves out any element that is not a control element,
        such as a WinUI flyout's 'Pop-up', which the raw walk in `_dialog_of`
        finds as a dialog."""
        out = c_void_p()
        proto = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, c_int, c_void_p,
                                   c_void_p, POINTER(c_void_p))
        self.call(self.FIND_ALL_BUILD_CACHE, proto, TREE_DESCENDANTS, condition,
                  automation().raw_view_request()._ptr, byref(out))
        return _ElementArray(out.value)

    def has_children(self):
        out = c_void_p()
        proto = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, c_int, c_void_p,
                                   POINTER(c_void_p))
        if not self._try(self.FIND_FIRST, proto, TREE_CHILDREN,
                         automation().true_condition(), byref(out)):
            return False
        if not out.value:
            return False
        _Element(out.value).release()
        return True

    def pattern(self, pattern_id):
        """The pattern object, or None. Absent is the usual answer and is not an
        error: most elements are not invokable."""
        out = c_void_p()
        proto = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, c_int,
                                   POINTER(c_void_p))
        if not self._try(self.GET_CURRENT_PATTERN, proto, pattern_id, byref(out)):
            return None
        return out.value or None

    @contextlib.contextmanager
    def _pattern(self, pattern_id):
        """The pattern as an interface for the length of a `with` block, or
        None when the element does not answer it. Released however the block
        is left."""
        handle = self.pattern(pattern_id)
        if not handle:
            yield None
            return
        pattern = _Interface(handle)
        try:
            yield pattern
        finally:
            pattern.release()

    def invoke(self):
        """Press it. Returns False when the element has no invoke pattern, which
        is the caller's cue to reach it another way rather than an error."""
        # IUIAutomationInvokePattern::Invoke is the first slot after IUnknown.
        return self._call_pattern(PATTERN_INVOKE, 3)

    def do_default_action(self):
        """The element's MSAA default action. Returns False when it has none.

        NOT THE SAME AS INVOKE everywhere: a hidden tray icon answers both
        with the same click to its app, but Invoke also moves the foreground
        to the invisible tray overflow, stranding the user's focus there.
        """
        # IUIAutomationLegacyIAccessiblePattern::DoDefaultAction, after Select.
        return self._call_pattern(PATTERN_LEGACY, 4)

    def _call_pattern(self, pattern_id, slot):
        """Call the pattern method at `slot`, which takes no arguments. False
        when the element does not answer the pattern."""
        with self._pattern(pattern_id) as pattern:
            if pattern is None:
                return False
            pattern.call(slot, ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p))
            return True

    def show_context_menu(self):
        """Ask the element to put up its context menu, as a right click does,
        with no pointer and no focus. Returns False where it is not offered:
        IUIAutomationElement3 is Windows 8.1 and later."""
        out = c_void_p()
        query = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, c_void_p,
                                   POINTER(c_void_p))
        if not self._try(0, query, byref(guid(IID_IUIAUTOMATION_ELEMENT3)),
                         byref(out)) or not out.value:
            return False
        element3 = _Interface(out.value)
        try:
            # IUIAutomationElement3::ShowContextMenu, after the 85 slots of
            # IUIAutomationElement, IUnknown's 3 included, and the 6
            # IUIAutomationElement2 adds.
            return element3._try(91, ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p))
        finally:
            element3.release()

    def state_of(self, pattern_id, slot):
        """Read a pattern's own state property, or None if it has none."""
        with self._pattern(pattern_id) as pattern:
            if pattern is None:
                return None
            out = c_int()
            proto = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, POINTER(c_int))
            if not pattern._try(slot, proto, byref(out)):
                return None
            return out.value

    def _act_through(self, action):
        """Make an `_Action`'s call, if the element answers its pattern.

        Returns an `Acted`, whose `applied` is False when the element does not
        answer that pattern: the caller's cue to try the next one.

        THE STATE IS PROVED, NOT ASSERTED. A web application never moves the
        Win32 witness, so the control's own state is the only evidence there,
        and it is read before the call and then WAITED ON until it differs or
        the budget runs out (see `_SETTLE_FOR`).
        """
        with self._pattern(action.pattern_id) as pattern:
            if pattern is None:
                return Acted(False)
            was = self.state_of(action.pattern_id, action.state_slot)
            try:
                pattern.call(action.call_slot,
                             ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p))
            except (UiaError, OSError):
                # An element can answer a pattern and still refuse the call,
                # as some open dropdowns refuse Expand. Fall through to the
                # next one.
                return Acted(False)
        if was is None:
            # No baseline, so nothing afterwards can prove a change.
            return Acted(True, None, None, action)
        return Acted(True, was, self._settled(action, was), action)

    def _settled(self, action, was):
        """The control's state once it has stopped being the one it started in.

        ALREADY IN THE GOAL STATE returns at once: choosing the option already
        chosen changes nothing, and waiting for a change would spend the whole
        budget.

        A failed reading is not a changed one. A control can be briefly
        unreadable while the application redraws.
        """
        if was == action.goal:
            return was
        deadline = time.monotonic() + _SETTLE_FOR
        while True:
            now = self.state_of(action.pattern_id, action.state_slot)
            if now is not None and now != was:
                return now
            if time.monotonic() >= deadline:
                return was
            time.sleep(_SETTLE_POLL)

    def select(self):
        """Choose this item, as clicking an option in a list does. A real
        selection, so the page's own change handler runs."""
        return self._act_through(SELECT)

    def toggle(self):
        """Flip a checkbox or a switch, with no click and no coordinates."""
        return self._act_through(TOGGLE)

    def open_or_close(self):
        """Open a dropdown or a group that is closed, and close one that is
        open, as clicking it does. Select does not need the list open, but a
        dropdown's options are not in the tree until it is, so opening is how
        the choices can be read. Closing shuts the list without a key press,
        so focus stays where it is."""
        opened = self.state_of(EXPAND.pattern_id, EXPAND.state_slot)
        return self._act_through(COLLAPSE if opened in _OPEN_STATES else EXPAND)

    def value(self):
        """The text a value pattern reports, or None if it has none. For a
        dropdown this is the option it is showing."""
        with self._pattern(PATTERN_VALUE) as pattern:
            if pattern is None:
                return None
            out = ctypes.c_wchar_p()
            proto = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p,
                                       POINTER(c_wchar_p))
            # get_CurrentValue, the slot after SetValue.
            if not pattern._try(4, proto, byref(out)):
                return None
            return _take_bstr(out)

    def text(self, limit):
        """The words in the control through its text pattern, up to `limit`
        characters, or None if it has no text pattern.

        The only way to the content of a control whose name is a label: see
        `TEXTUAL`. Also the whole of a multi-line edit box, which the value
        pattern may not give in full.
        """
        with self._pattern(PATTERN_TEXT) as pattern:
            if pattern is None:
                return None
            out = c_void_p()
            proto = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p,
                                       POINTER(c_void_p))
            # IUIAutomationTextPattern::get_DocumentRange. Before it:
            # RangeFromPoint, RangeFromChild, GetSelection, GetVisibleRanges.
            if not pattern._try(7, proto, byref(out)) or not out.value:
                return None
            document = _Interface(out.value)
        try:
            words = ctypes.c_wchar_p()
            proto = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, c_int,
                                       POINTER(c_wchar_p))
            # IUIAutomationTextRange::GetText, after Clone, Compare,
            # CompareEndpoints, ExpandToEnclosingUnit, FindAttribute, FindText,
            # GetAttributeValue, GetBoundingRectangles, GetEnclosingElement.
            if not document._try(12, proto, limit, byref(words)):
                return None
            return _take_bstr(words)
        finally:
            document.release()

    def caret_line(self, limit):
        """The line of text the caret is on, up to `limit` characters, or None
        when the control has no text pattern or no caret."""
        caret = self.caret(limit)
        return caret and caret[1]

    def caret(self, limit):
        """(selected text, the line it starts on, the caret's character on
        that line counting from 1), the texts up to `limit` characters, or
        None when the control has no text pattern or no caret.

        THE LINE IS CLIPPED TO THE CONTROL. Chromium's line is the line of
        the page, so a one-line box's would otherwise include its label.
        """
        held = []
        with self._pattern(PATTERN_TEXT) as pattern:
            if pattern is None:
                return None
            out = c_void_p()
            proto = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p,
                                       POINTER(c_void_p))
            # IUIAutomationTextPattern: GetSelection is 5, get_DocumentRange 7.
            if not pattern._try(5, proto, byref(out)) or not out.value:
                return None
            ranges = _Interface(out.value)
            document = c_void_p()
            if not pattern._try(7, proto, byref(document)) \
                    or not document.value:
                ranges.release()
                return None
            held.append(_Interface(document.value))
        try:
            try:
                # IUIAutomationTextRangeArray: get_Length, then GetElement.
                length = c_int()
                if not ranges._try(3, ctypes.WINFUNCTYPE(
                        ctypes.HRESULT, c_void_p, POINTER(c_int)),
                        byref(length)) or length.value < 1:
                    return None
                first = c_void_p()
                if not ranges._try(4, ctypes.WINFUNCTYPE(
                        ctypes.HRESULT, c_void_p, c_int, POINTER(c_void_p)),
                        0, byref(first)) or not first.value:
                    return None
                held.append(_Interface(first.value))
            finally:
                ranges.release()
            document, selection = held
            selected = _range_text(selection, limit)
            line = _clone(selection)
            if line is None:
                return None
            held.append(line)
            if not line._try(6, ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p,
                                                   c_int), _TEXT_UNIT_LINE):
                return None
            # Never wider than the control: Start no earlier than its start,
            # End no later than its end.
            if _compare(line, _START, document, _START) < 0:
                _move(line, _START, document, _START)
            if _compare(line, _END, document, _END) > 0:
                _move(line, _END, document, _END)
            before = _clone(line)
            if before is None:
                return None
            held.append(before)
            _move(before, _END, selection, _START)
            column = len(_range_text(before, _COLUMN_LIMIT) or "") + 1
            return selected, _range_text(line, limit), column
        finally:
            for item in held:
                item.release()

    def set_range_value(self, number):
        """Move a slider or spin box to `number` through its range value
        pattern. False if it has none, or refuses: out of range or read
        only."""
        with self._pattern(PATTERN_RANGE_VALUE) as pattern:
            if pattern is None:
                return False
            proto = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p,
                                       ctypes.c_double)
            try:
                # IUIAutomationRangeValuePattern::SetValue, first slot after
                # IUnknown.
                pattern.call(3, proto, ctypes.c_double(number))
            except (UiaError, OSError):
                return False
            return True

    def range_value(self):
        """A slider's or spin box's level, or None if it has no range value
        pattern."""
        with self._pattern(PATTERN_RANGE_VALUE) as pattern:
            if pattern is None:
                return None
            out = ctypes.c_double()
            proto = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p,
                                       POINTER(ctypes.c_double))
            # get_CurrentValue, the slot after SetValue.
            if not pattern._try(4, proto, byref(out)):
                return None
            return out.value

    def set_value(self, text):
        """Put text straight into a field, with no keystrokes: nothing for a
        screen reader to echo, and nothing that can land in the wrong window.
        Fails on anything without a value pattern, including most rich editors.
        """
        with self._pattern(PATTERN_VALUE) as pattern:
            if pattern is None:
                return False
            proto = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, c_wchar_p)
            try:
                # IUIAutomationValuePattern::SetValue, first slot after
                # IUnknown.
                pattern.call(3, proto, c_wchar_p(text))
            except (UiaError, OSError):
                return False
            return True


class _ElementArray(_Interface):
    """IUIAutomationElementArray."""

    GET_LENGTH = 3
    GET_ELEMENT = 4

    def __len__(self):
        out = c_int()
        proto = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, POINTER(c_int))
        self.call(self.GET_LENGTH, proto, byref(out))
        return out.value

    def __getitem__(self, index):
        out = c_void_p()
        proto = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, c_int,
                                   POINTER(c_void_p))
        self.call(self.GET_ELEMENT, proto, index, byref(out))
        return _Element(out.value)


# IUIAutomationTextRange endpoints, and how far into a line the caret's
# character is counted.
_START, _END = 0, 1
_COLUMN_LIMIT = 10000


def _range_text(text_range, limit):
    """IUIAutomationTextRange::GetText, or None."""
    words = ctypes.c_wchar_p()
    if not text_range._try(12, ctypes.WINFUNCTYPE(
            ctypes.HRESULT, c_void_p, c_int, POINTER(c_wchar_p)),
            limit, byref(words)):
        return None
    return _take_bstr(words)


def _clone(text_range):
    """IUIAutomationTextRange::Clone, or None."""
    out = c_void_p()
    if not text_range._try(3, ctypes.WINFUNCTYPE(
            ctypes.HRESULT, c_void_p, POINTER(c_void_p)), byref(out)) \
            or not out.value:
        return None
    return _Interface(out.value)


def _compare(text_range, endpoint, other, other_endpoint):
    """IUIAutomationTextRange::CompareEndpoints: negative when this endpoint
    is before the other's. 0 when it cannot be told."""
    out = c_int()
    if not text_range._try(5, ctypes.WINFUNCTYPE(
            ctypes.HRESULT, c_void_p, c_int, c_void_p, c_int, POINTER(c_int)),
            endpoint, other._ptr, other_endpoint, byref(out)):
        return 0
    return out.value


def _move(text_range, endpoint, other, other_endpoint):
    """IUIAutomationTextRange::MoveEndpointByRange."""
    text_range._try(15, ctypes.WINFUNCTYPE(
        ctypes.HRESULT, c_void_p, c_int, c_void_p, c_int),
        endpoint, other._ptr, other_endpoint)


def _first_name(pattern, slot):
    """The name of the first element in the array a pattern method returns,
    or None."""
    out = c_void_p()
    proto = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, POINTER(c_void_p))
    if not pattern._try(slot, proto, byref(out)) or not out.value:
        return None
    array = _ElementArray(out.value)
    try:
        if not len(array):
            return None
        element = array[0]
        try:
            return element.name() or None
        finally:
            element.release()
    except (UiaError, OSError):
        return None
    finally:
        array.release()


class _TreeWalker(_Interface):
    """IUIAutomationTreeWalker."""

    GET_PARENT = 3

    def parent(self, element):
        """The element's parent, or None at the top of the tree."""
        out = c_void_p()
        proto = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, c_void_p,
                                   POINTER(c_void_p))
        if not self._try(self.GET_PARENT, proto, element._ptr, byref(out)) \
                or not out.value:
            return None
        return _Element(out.value)


class _Automation(_Interface):
    """IUIAutomation."""

    ELEMENT_FROM_HANDLE = 6
    ELEMENT_FROM_POINT = 7
    GET_FOCUSED_ELEMENT = 8
    RAW_VIEW_WALKER = 16
    CREATE_CACHE_REQUEST = 20
    CREATE_TRUE_CONDITION = 21
    CREATE_PROPERTY_CONDITION = 23
    CREATE_OR_CONDITION = 28

    def dialog_condition(self):
        """The condition matching elements that are dialogs, kept like
        `true_condition`. Raises UiaError on a Windows too old to have the
        property."""
        cached = getattr(self, "_dialog", None)
        if cached:
            return cached
        value = _Variant(vt=_VT_BOOL, value=_VARIANT_TRUE)
        out = c_void_p()
        proto = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, c_int, _Variant,
                                   POINTER(c_void_p))
        self.call(self.CREATE_PROPERTY_CONDITION, proto, PROPERTY_IS_DIALOG,
                   value, byref(out))
        self._dialog = out.value
        return self._dialog

    def element_from_point(self, x, y):
        """The element on top at a screen point."""
        out = c_void_p()
        proto = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, wintypes.POINT,
                                   POINTER(c_void_p))
        self.call(self.ELEMENT_FROM_POINT, proto, wintypes.POINT(x, y),
                   byref(out))
        return _Element(out.value)

    def raw_walker(self):
        """The walker over every element, kept like `true_condition`."""
        cached = getattr(self, "_walker", None)
        if cached is not None:
            return cached
        out = c_void_p()
        proto = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, POINTER(c_void_p))
        self.call(self.RAW_VIEW_WALKER, proto, byref(out))
        self._walker = _TreeWalker(out.value)
        return self._walker

    def element_from_handle(self, hwnd):
        out = c_void_p()
        proto = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, wintypes.HWND,
                                   POINTER(c_void_p))
        self.call(self.ELEMENT_FROM_HANDLE, proto, wintypes.HWND(hwnd),
                   byref(out))
        return _Element(out.value)

    def focused_element(self):
        out = c_void_p()
        proto = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, POINTER(c_void_p))
        self.call(self.GET_FOCUSED_ELEMENT, proto, byref(out))
        return _Element(out.value)

    def live_condition(self):
        """The condition matching live regions, polite or assertive, kept
        like `true_condition`."""
        cached = getattr(self, "_live", None)
        if cached:
            return cached
        proto = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, c_int, _Variant,
                                   POINTER(c_void_p))
        made = []
        for setting in (1, 2):
            out = c_void_p()
            self.call(self.CREATE_PROPERTY_CONDITION, proto,
                       PROPERTY_LIVE_SETTING, _Variant(vt=_VT_I4, value=setting),
                       byref(out))
            made.append(out.value)
        out = c_void_p()
        self.call(self.CREATE_OR_CONDITION, ctypes.WINFUNCTYPE(
            ctypes.HRESULT, c_void_p, c_void_p, c_void_p, POINTER(c_void_p)),
            made[0], made[1], byref(out))
        self._live = out.value
        return self._live

    def true_condition(self):
        """The condition that matches everything. Made once and kept: every
        reading walks with it, and each one made is a COM object that
        nothing releases."""
        cached = getattr(self, "_true", None)
        if cached:
            return cached
        out = c_void_p()
        proto = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, POINTER(c_void_p))
        self.call(self.CREATE_TRUE_CONDITION, proto, byref(out))
        self._true = out.value
        return self._true

    def raw_view_request(self):
        """A cache request whose tree filter is the raw view, kept like
        `true_condition`. It caches nothing: it exists so `find_all_raw`
        can search past the control view."""
        cached = getattr(self, "_raw_request", None)
        if cached is not None:
            return cached
        out = c_void_p()
        proto = ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, POINTER(c_void_p))
        self.call(self.CREATE_CACHE_REQUEST, proto, byref(out))
        request = _Interface(out.value)
        # IUIAutomationCacheRequest::put_TreeFilter. A condition matching
        # everything is the raw view.
        request.call(9, ctypes.WINFUNCTYPE(ctypes.HRESULT, c_void_p, c_void_p),
                     self.true_condition())
        self._raw_request = request
        return request


# One automation object per THREAD. COM apartments are per-thread and a UIA
# client cannot be shared across them, while the driving calls arrive on
# whatever worker thread the tool ran on.
_local = threading.local()


def automation():
    existing = getattr(_local, "automation", None)
    if existing is not None:
        return existing
    _ole32.CoInitializeEx(None, COINIT_APARTMENTTHREADED)
    out = c_void_p()
    result = _ole32.CoCreateInstance(
        byref(guid(CLSID_CUIAUTOMATION)), None, CLSCTX_INPROC_SERVER,
        byref(guid(IID_IUIAUTOMATION)), byref(out),
    )
    if result != S_OK or not out.value:
        raise UiaError(f"UI Automation would not start: 0x{result & 0xFFFFFFFF:08x}")
    _local.automation = _Automation(out.value)
    return _local.automation


class Found(Control):
    """One numbered control as UI Automation found it (`selfdrive.reading`),
    its kind a UIA control type id, said by `CONTROL_TYPES`. Looked up again
    by its index when it is acted on (`_with_element`)."""

    def __init__(self, index, name, control, enabled, **details):
        super().__init__(index, name, control,
                         CONTROL_TYPES.get(control, "control"), enabled,
                         **details)


# The caret's line is for knowing where typing would go, not for reading the
# document; `read` gives that.
_CARET_LINE_LIMIT = 200


class Focus:
    """Where keyboard focus is: the evidence a key press can be judged by.

    Chromium keeps Win32 focus on one render window for the whole page, so only
    UIA can see focus move inside it. A dropdown's value says whether an arrow
    reached it or was taken by the screen reader's reading mode.
    """

    __slots__ = ("identity", "name", "role", "control", "value", "expanded",
                 "length", "toggled", "selected", "level", "caret_line", "selection",
                 "column", "place", "container", "headers", "dialog")

    def __init__(self, identity, name, role, value, expanded, length=None,
                 toggled=None, selected=None, level=None, caret_line=None,
                 selection=None, column=None, place=None, container=None,
                 headers=None, dialog=None, control=None):
        self.identity = identity
        self.name = name
        self.role = role
        # The UIA control type id `role` puts into words. Not worked out from
        # `role`, which says more: a button that toggles is a "toggle button".
        self.control = control
        # `value` is cut short for reporting; `length` is the whole value's,
        # so text added past the cut still reads as a change.
        self.value = value
        self.expanded = expanded
        self.length = len(value or "") if length is None else length
        # What a key can change on the focused control without moving focus
        # or its value: Space on a checkbox (toggled) or a radio button
        # (selected), an arrow on a slider (level), an arrow or Shift+arrow
        # in text (the caret's line, its character on it, the selected text).
        self.toggled = toggled
        self.selected = selected
        self.level = level
        self.caret_line = caret_line
        self.selection = selection
        self.column = column
        # Where `column` is, in words: "at the end of its text".
        self.place = place
        # (role, name) of the list, tree, menu or group an item is in.
        # Chromium focuses a list's option and never the list, so the list's
        # own label is otherwise nowhere in the reading.
        self.container = container
        # (row header, column header) names of a grid cell, either None.
        self.headers = headers
        # (runtime id, name) of the dialog around the control, () for none,
        # None when not read: only the reading before an action reads it.
        # See `focus_in`.
        self.dialog = dialog

    def state(self):
        """Everything a key can change on this control, for comparing two
        readings of it. A key that changes only something left out here is
        reported as having no way to tell what it did."""
        return (self.name, self.value, self.length, self.expanded,
                self.toggled, self.selected, self.level, self.caret_line,
                self.selection, self.column)

    def same_control(self, other):
        return other is not None and self.identity == other.identity

    def is_on(self, signature):
        """Whether this is the control a reading numbered as `signature`, a
        (control type, name) pair."""
        return (self.control, self.name) == tuple(signature)

    def label(self):
        return f"{self.role} '{self.name}'" if self.name else self.role

    def describe(self, with_container=False):
        """`with_container` names the list or group too, as a screen reader
        does on arriving in it."""
        text = self.label()
        if with_container and self.container:
            role, name = self.container
            text += f" in {role} '{name}'"
        if self.headers:
            row, column = self.headers
            if column:
                text += f", column '{column}'"
            if row:
                text += f", row '{row}'"
        if self.value:
            text += f", showing '{self.value}'"
        elif self.column is not None and not self.length:
            # A caret is read only from text controls. Without the word, an
            # empty document reads like any other.
            text += ", empty"
        if self.expanded is not None:
            text += ", open" if self.expanded else ", closed"
        if self.toggled is not None:
            words = _CHECKED if self.role in _TICKED else _PRESSED
            text += ", " + words.get(self.toggled, "partly set")
        if self.selected is not None:
            text += ", selected" if self.selected else ", not selected"
        if self.level is not None and not self.value:
            text += f", at {self.level:g}"
        if self.selection:
            text += f", with '{self.selection}' selected"
        # A one-line box's line is its value, already said.
        if self.caret_line and self.caret_line != self.value:
            text += f", caret on the line '{self.caret_line}'"
        return text

    def is_called(self, words):
        """Whether `words`, lower case, start a word of this control's name or
        of the list or group it is in. At a word start, so "file" stops on
        File and not on Profile."""
        pattern = re.compile(r"(?<!\w)" + re.escape(words))
        names = [self.name or ""]
        if self.container:
            names.append(self.container[1])
        return any(pattern.search(name.lower()) for name in names)

    def changes_from(self, before):
        """What a key changed on this control, as phrases that follow its
        label: "is now checked", "now shows '50'"."""
        said = []
        if _words(self.name) != _words(before.name):
            said.append(f"is now called '{self.name}'" if self.name
                        else "has lost its name")
        if self.value != before.value:
            said.append(f"now shows '{self.value}'" if self.value
                        else "is now empty")
        elif self.length != before.length:
            said.append(f"now holds {self.length} characters")
        if self.expanded != before.expanded and self.expanded is not None:
            said.append("is now open" if self.expanded else "is now closed")
        if self.toggled != before.toggled and self.toggled is not None:
            words = _CHECKED if self.role in _TICKED else _PRESSED
            said.append("is now " + words.get(self.toggled, "partly set"))
        if self.selected != before.selected and self.selected is not None:
            said.append("is now selected" if self.selected
                        else "is no longer selected")
        # A level that is also the value has been said already.
        if self.level != before.level and self.value == before.value \
                and self.level is not None:
            said.append(f"is now at {self.level:g}")
        if self.selection != before.selection:
            said.append(f"has '{self.selection}' selected" if self.selection
                        else "has nothing selected")
        # A selection says where the caret is already.
        if not self.selection:
            if self.caret_line != before.caret_line and self.caret_line:
                said.append(f"has the caret on the line '{self.caret_line}'")
            elif self.column != before.column and self.place:
                said.append(f"has the caret {self.place}")
        return said


def _caret_place(line, column, whole):
    """Where the caret is on `line`, in words, `column` counting from 1.
    `whole` means the line is all of the control's text."""
    if whole and not line.strip("\r\n"):
        # Not "at the start of its text": there is none.
        return "in its text, which is empty"
    where = "its text" if whole else "the line"
    if column <= 1:
        return f"at the start of {where}"
    if column > len(line.rstrip("\r\n")):
        return f"at the end of {where}"
    after = line[column - 1:]
    if not after[0].isspace():
        return f"before '{after.split()[0]}'"
    words = line[:column - 1].split()
    return f"after '{words[-1]}'" if words else f"at character {column}"


def _words(name):
    """A name without its symbols. A page that marks a ticked menu item with a
    generated tick puts the tick in the name, and that is not a rename."""
    return re.sub(r"[^\w]+", " ", name or "").strip().lower()


_CHECKED = {0: "not checked", 1: "checked", 2: "partly checked"}
# Toggled controls that are ticked rather than switched on.
_TICKED = {"checkbox", "menu item"}
_PRESSED = {0: "off", 1: "on"}

# Controls that sit inside a list, tree, menu or group, and what they sit in.
# An unnamed group is passed over: Chromium and WinUI put them between a list
# and its items. Any other container ends the search, named or not, so an
# item is never credited to a group further out, such as the page section
# around an unnamed menu.
_ITEMS = {"list item", "tree item", "radio button", "data item", "menu item",
          "tab item", "checkbox"}
_CONTAINERS = {"list", "tree", "table", "data grid", "menu", "menu bar", "tab"}
_CONTAINER_DEPTH = 4


def _ancestors(element, depth, walker=None):
    """The element's parents, nearest first, at most `depth` of them.

    Each is released as the loop moves past it, and the one in hand when the
    loop is left early, by a return or an exception, as the generator is
    closed; so none may be kept beyond its own iteration."""
    walker = walker or automation().raw_walker()
    current = walker.parent(element)
    for _ in range(depth):
        if current is None:
            return
        try:
            yield current
            above = walker.parent(current)
        finally:
            current.release()
        current = above
    if current is not None:
        current.release()


def _container_of(element):
    """(role, name) of the list, tree, menu or named group an item is in, or
    None."""
    for current in _ancestors(element, _CONTAINER_DEPTH):
        role = CONTROL_TYPES.get(current.control_type(), "control")
        name = current.name()
        if role in _CONTAINERS:
            return (role, name) if name else None
        if role == "group" and name:
            return role, name
    return None


def _dialog_of(element):
    """(runtime id, name) of the nearest dialog around an element, or None."""
    for current in _ancestors(element, _ANCESTOR_DEPTH):
        if current.is_dialog():
            return current.runtime_id(), current.name()
    return None


def focus_in_document():
    """Whether keyboard focus is in a document, such as a web page, or on one.
    There a screen reader's reading mode takes a letter for its own quick
    navigation."""
    try:
        element = automation().focused_element()
    except (UiaError, OSError):
        return False
    try:
        if element.control_type() == CONTROL_DOCUMENT:
            return True
        return any(current.control_type() == CONTROL_DOCUMENT
                   for current in _ancestors(element, _ANCESTOR_DEPTH))
    except (UiaError, OSError):
        return False
    finally:
        element.release()


def focused_dialog():
    """(runtime id, name) of the dialog around the focused control, or None."""
    try:
        element = automation().focused_element()
    except (UiaError, OSError):
        return None
    try:
        return _dialog_of(element)
    except (UiaError, OSError):
        return None
    finally:
        element.release()


def _menu_or(element):
    """The focused `element`, or the popup menu holding the keyboard when
    focus is not on one of its items. `element` is released when it is
    replaced, and left to the caller when this raises."""
    if element.control_type() == CONTROL_MENU_ITEM:
        return element
    menu = windows.menu_holding_keyboard()
    if menu is None:
        return element
    held = automation().element_from_handle(menu)
    element.release()
    return held


# Long enough for a dropdown to show its option, short enough that a whole
# document in an edit box does not become the report.
_FOCUS_VALUE_LIMIT = 80


def focus_in(dialog=False):
    """Where keyboard focus is right now, or None if UIA cannot say.

    `dialog` also reads the dialog around it: a walk to the top of the tree,
    so it is done for the reading before an action, not on every poll.

    NO PROCESS CHECK. The caller has established that the target holds the
    foreground, and a WebView2 page runs in msedgewebview2.exe rather than the
    process that owns the window, so comparing pids rejects the right answer.

    AN OPEN POPUP MENU WITH NOTHING IN IT SELECTED IS WHERE FOCUS IS, as a
    screen reader reports it, though UIA still names the control the menu
    opened from (`windows.menu_holding_keyboard`). Read that way, a key that
    opens the menu reads as focus moving to it, and Escape as focus coming
    back.
    """
    try:
        element = automation().focused_element()
    except (UiaError, OSError):
        return None
    try:
        element = _menu_or(element)
    except (UiaError, OSError):
        element.release()
        return None
    try:
        control = element.control_type()
        identity = element.runtime_id()
        name = element.name()
        role = CONTROL_TYPES.get(control, "control")
        password = element.is_password()
        value = None if password else element.value()
        length = len(value or "")
        if value:
            # One line, or a report reads "First lineSecond line" aloud.
            value = _one_line(value, _FOCUS_VALUE_LIMIT)
        state = element.state_of(EXPAND.pattern_id, EXPAND.state_slot)
        expanded = None if state in (None, _LEAF_NODE) else state != 0
        toggled = element.state_of(TOGGLE.pattern_id, TOGGLE.state_slot)
        if role == "button" and toggled is not None:
            # A switch and a toggle button are both buttons to UIA; the
            # localised type says which.
            kind = element.localized_type()
            role = kind if kind and kind.lower() != "button" else "toggle button"
        selected = element.state_of(SELECT.pattern_id, SELECT.state_slot)
        caret_line = selection = column = place = None
        if control in (CONTROL_EDIT, CONTROL_DOCUMENT) and not password:
            caret = element.caret(_CARET_LINE_LIMIT)
            if caret is not None:
                # Chromium gives an empty field's line as an object
                # replacement character, which a reader would say as a
                # symbol.
                line = (caret[1] or "").replace("￼", "")
                selection = _one_line(caret[0] or "", _FOCUS_VALUE_LIMIT) or None
                caret_line = _one_line(line, _CARET_LINE_LIMIT)
                column = caret[2]
                place = _caret_place(line, column, caret_line == value)
        return Focus(identity or (control, name), name, role, value, expanded,
                     length, toggled,
                     selected=None if selected is None else bool(selected),
                     level=element.range_value(), caret_line=caret_line,
                     selection=selection, column=column, place=place,
                     container=_container_of(element) if role in _ITEMS
                     else None,
                     headers=element.headers() if role == "data item" else None,
                     dialog=(_dialog_of(element) or ()) if dialog else None,
                     control=control)
    finally:
        element.release()


def refocus(hwnd, focus):
    """Put keyboard focus back on the control a `focus_in` reading describes,
    anywhere in the window, and say whether it is there now.

    BY RUNTIME ID, THEN BY ROLE AND NAME. A web page can rebuild a control
    while the user reads it, which gives it a new runtime id; the same role
    and name, found once in the window, is the same control to the user.
    Found twice is not guessed between.
    """
    tree = automation().element_from_handle(hwnd)
    array = tree.find_all(automation().true_condition())
    chosen, named = None, []
    try:
        for position in range(len(array)):
            element = array[position]
            if element.runtime_id() == focus.identity:
                chosen = element
                break
            if (focus.name and element.name() == focus.name
                    and element.control_type() == focus.control):
                named.append(element)
                continue
            element.release()
        if chosen is None and len(named) == 1:
            chosen = named.pop()
        if chosen is None:
            return False
        chosen.set_focus()
    except (UiaError, OSError) as exc:
        log(f"refocus: {type(exc).__name__}: {exc}")
        return False
    finally:
        for element in [chosen, *named]:
            if element is not None:
                element.release()
        array.release()
        tree.release()
    now = focus_in()
    return now is not None and (now.same_control(focus) or (
        bool(focus.name)
        and (now.control, now.name) == (focus.control, focus.name)))


def focused_text():
    """The whole value of the focused control, which changes as each typed
    character lands, or None if it has no value to read. One pattern call,
    cheap enough to ask after every keystroke, which `focus_in` is not."""
    try:
        element = automation().focused_element()
    except (UiaError, OSError):
        return None
    try:
        return None if element.is_password() else element.value()
    finally:
        element.release()


def focus_document(hwnd):
    """Put keyboard focus in the first document in a window: the page, in a
    browser. Returns False if the window has none.

    RAISING A BROWSER DOES NOT PUT FOCUS IN ITS PAGE. Activation restores
    whatever Chromium last focused, which after a fresh tab or a stray Alt is
    the address bar or the menu button. The browser's own controls are not
    documents, so the first document in tree order is the page.
    """
    tree = automation().element_from_handle(hwnd)
    array = tree.find_all(automation().true_condition())
    try:
        for position in range(len(array)):
            element = array[position]
            try:
                if element.control_type() == CONTROL_DOCUMENT:
                    element.set_focus()
                    return True
            finally:
                element.release()
        return False
    finally:
        array.release()
        tree.release()


def _has_area(rect):
    return rect is not None and rect[2] > rect[0] and rect[3] > rect[1]


def _client_frame(hwnd):
    """Where the window's client area is on screen, and its size."""
    origin = wintypes.POINT(0, 0)
    _user32.ClientToScreen(hwnd, byref(origin))
    size = wintypes.RECT()
    _user32.GetClientRect(hwnd, byref(size))
    return (origin.x, origin.y), (size.right, size.bottom)


def client_box(rect, frame):
    """A screen rectangle in the window's client coordinates, the space click
    and see use, clipped to the client area. None when less than two pixels
    of it is inside, such as a control scrolled out of view."""
    if not _has_area(rect):
        return None
    (left_edge, top_edge), (width, height) = frame
    left = max(rect[0] - left_edge, 0)
    top = max(rect[1] - top_edge, 0)
    right = min(rect[2] - left_edge, width)
    bottom = min(rect[3] - top_edge, height)
    if right - left < 2 or bottom - top < 2:
        return None
    return left, top, right, bottom


# Which states are asked of which controls, so a reading costs one or two
# calls per control rather than one per pattern.
_HAS_TOGGLE = {50000, 50002, 50011}
_HAS_EXPAND = {50000, 50003, 50011, 50024, 50031}
_HAS_SELECTED = {50007, 50013, 50019, 50024, 50029}
_HAS_VALUE = {50003, 50004, 50015, 50016}
# Slider and spinner: a level, through the range value pattern.
_HAS_LEVEL = {50015, 50016}
_SLIDER = 50015
_TREE_ITEM = 50024


def _shown_value(element, control):
    """What a control shows as its value: its text or, for a slider or
    spinner with no value pattern, its level. None if it shows nothing."""
    value = element.value()
    if not value and control in _HAS_LEVEL:
        level = element.range_value()
        value = f"{level:g}" if level is not None else None
    return value


def _state_words(element, control):
    """What a control says about its own state, as a reading lists it: "not
    checked, closed". Static: the words a screen reader adds after the name."""
    words = []
    if control in _HAS_VALUE and not element.is_password():
        value = _shown_value(element, control)
        if value:
            words.append(f"showing '{_one_line(value, _LINE_VALUE_LIMIT)}'")
    if control in _HAS_EXPAND:
        state = element.state_of(EXPAND.pattern_id, EXPAND.state_slot)
        if state not in (None, _LEAF_NODE):
            words.append("open" if state else "closed")
    if control in _HAS_TOGGLE:
        toggled = element.state_of(TOGGLE.pattern_id, TOGGLE.state_slot)
        if toggled is not None:
            ticked = CONTROL_TYPES.get(control) in _TICKED
            words.append((_CHECKED if ticked else _PRESSED).get(toggled,
                                                                "partly set"))
    if control in _HAS_SELECTED:
        selected = element.state_of(SELECT.pattern_id, SELECT.state_slot)
        if selected is not None:
            words.append("selected" if selected else "not selected")
    return ", ".join(words)


# A status line, not a document: a region longer than this is cut.
_LIVE_LIMIT = 300


def region_text(element, condition, limit, cached=False):
    """What a live region says now, as a screen reader would read it.

    A WEB LIVE REGION HAS NO WORDS OF ITS OWN. In WebView2 the region is a
    nameless group or status bar with no text pattern, and the words are in
    the text elements below it, walked with `condition` (None skips the
    walk). A XAML text block is the other way round: its text pattern has
    the words and its name may be a label, so the text pattern is asked
    first. `cached` reads the name from an event's cache. The condition is
    the caller's because `automation()` belongs to the driving threads and
    an event handler holds its own.
    """
    words = (element.text(limit)
             or (element.cached_name() if cached else element.name())).strip()
    if words or condition is None:
        return words
    parts = []
    array = element.find_all(condition)
    try:
        for position in range(len(array)):
            child = array[position]
            try:
                if child.control_type() in TEXTUAL:
                    parts.append(child.name())
            finally:
                child.release()
    finally:
        array.release()
    return " ".join(part for part in parts if part)


def live_regions(hwnd):
    """What each live region in a window says now, in tree order. [] when
    there are none or the question cannot be asked. A region that fails part
    way is logged, and the regions read before it are kept."""
    try:
        tree = automation().element_from_handle(hwnd)
        array = tree.find_all(automation().live_condition())
    except (UiaError, OSError):
        return []
    said = []
    everything = automation().true_condition()
    try:
        for position in range(len(array)):
            region = array[position]
            try:
                words = region_text(region, everything, _LIVE_LIMIT)
                if words:
                    said.append(_one_line(words, _LIVE_LIMIT))
            finally:
                region.release()
    except (UiaError, OSError) as exc:
        log(f"uia: live regions read {len(said)} of {len(array)}: {exc}")
    finally:
        array.release()
        tree.release()
    return said


# Control types that hold a part of a window together: what "the focused
# region" is when nothing around focus is a dialog. A document is left out on
# purpose, since a web page is one document and narrowing to it narrows
# nothing.
_REGIONS = {50008, 50009, 50010, 50018, 50021, 50023, 50026, 50028, 50032,
            50033, 50036}


def scope_in(hwnd, within):
    """The part of a window named by `within`, as a `Scope`, or None when the
    window has no such part: no dialog is open, or focus is elsewhere."""
    try:
        window = automation().element_from_handle(hwnd)
    except (UiaError, OSError):
        return None
    try:
        element = (_topmost_dialog(window) if within == "dialog"
                   else _focused_region(window))
    except (UiaError, OSError):
        return None
    finally:
        window.release()
    if element is None:
        return None
    try:
        return Scope(_scope_label(element), _descendant_ids(element))
    except (UiaError, OSError):
        return None
    finally:
        element.release()


def _topmost_dialog(window):
    """The dialog opened last inside a window, or None. Dialogs come in tree
    order, so one opened from another comes after it, and a dialog inside a
    raw-view 'Pop-up' after the pop-up.

    THE RAW VIEW, not FindAll: FindAll sees only the control view, which
    leaves out a WinUI flyout's 'Pop-up' that `_dialog_of` calls a dialog, and
    with it a dialog inside one, such as the one over Hydra's Go to folder."""
    array = window.find_all_raw(automation().dialog_condition())
    try:
        count = len(array)
        return array[count - 1] if count else None
    finally:
        array.release()


def _focused_region(window):
    """The nearest dialog, list or group around the focused control, or None
    when focus is somewhere else entirely or nothing but the window itself
    holds it.

    The walk up is also what proves focus is in THIS window: a region found on
    the way is kept only once the window is reached above it, or focus in
    another app would narrow this reading to a part of that one.
    """
    identity = window.runtime_id()
    if identity is None:
        return None
    try:
        element = automation().focused_element()
    except (UiaError, OSError):
        return None
    walker = automation().raw_walker()
    chain = [element]
    region = None
    inside = False
    while len(chain) <= _ANCESTOR_DEPTH:
        current = chain[-1]
        if current.runtime_id() == identity:
            inside = True
            break
        if region is None and (current.is_dialog()
                               or current.control_type() in _REGIONS):
            region = current
        above = walker.parent(current)
        if above is None:
            break
        chain.append(above)
    for walked in chain:
        if walked is not region or not inside:
            walked.release()
    return region if inside else None


def _scope_label(element):
    role = ("dialog" if element.is_dialog()
            else CONTROL_TYPES.get(element.control_type(), "part"))
    name = element.name()
    return f"the {role} '{name}'" if name else f"the {role}"


def _descendant_ids(element):
    """The runtime ids of an element and everything below it."""
    ids = set()
    identity = element.runtime_id()
    if identity is not None:
        ids.add(identity)
    array = element.find_all(automation().true_condition())
    try:
        for position in range(len(array)):
            below = array[position]
            try:
                identity = below.runtime_id()
            finally:
                below.release()
            if identity is not None:
                ids.add(identity)
    finally:
        array.release()
    return ids


def _gather(hwnd, found, read):
    """Fill `found`, a `reading.Controls`, from the window's walk, `read`
    (index, element, control type, name, identity, popup) giving the
    `Found` of each control it wants in full."""
    popups = popup_ids(hwnd)
    for element, control, name, identity in _actionable(hwnd):
        try:
            popup = identity in popups
            index = found.number(control, name, identity, popup)
            if index is not None:
                found.add(read(index, element, control, name, identity,
                               popup))
            elif found.cut and not popups:
                # A popup's controls come last, so with one open the walk
                # goes on to reach them, though only counting on the way.
                break
        finally:
            element.release()
    if found.cut:
        log(f"window reading: cut at {len(found)} controls")
    return found


def read_window(hwnd, scope=None, containing=None, limit=MOST_LISTED):
    """What is actionable in a window, in tree order, as a
    `reading.Controls`, narrowed to `scope` and to what mentions
    `containing`. Static text is left out: the user's own screen reader reads
    the words."""
    frame = _client_frame(hwnd)

    def read(index, element, control, name, identity, popup):
        # OFFSCREEN IS REPORTED, NOT HIDDEN. UIA calls everything below the
        # fold offscreen, so dropping it throws away most of a page, and
        # invoke works on it anyway.
        focused = element.has_focus()
        caret = None
        if focused and control in (CONTROL_EDIT, CONTROL_DOCUMENT):
            line = element.caret_line(_CARET_LINE_LIMIT)
            if line is not None:
                caret = _one_line(line, _CARET_LINE_LIMIT)
        return Found(
            index, name, control,
            element.enabled(), offscreen=element.offscreen(),
            shortcut=element.accelerator_key(),
            access_key=element.access_key(),
            help_text=_one_line(element.help_text(), _LINE_VALUE_LIMIT),
            automation_id=element.automation_id(),
            focused=focused, caret_line=caret,
            box=client_box(element.bounding_rect(), frame),
            state=_state_words(element, control),
            identity=identity, popup=popup)

    return _gather(hwnd, Controls(scope, containing, limit), read)


def boxes(hwnd, limit=MOST_LISTED, hit_test=False):
    """Where each control a reading numbers is now, as a `reading.Controls`
    whose controls hold no more than that, the box None when it is out of
    view. For outlining a picture, so one property per control rather than
    everything `read_window` asks.

    `hit_test` checks each control is what is ON TOP at its centre, and
    marks one that is not as covered, with no box. A BOUNDING RECTANGLE SAYS
    WHERE A CONTROL IS, NOT WHETHER IT CAN BE SEEN: with a settings dialog
    open in Hydra, the toolbar under it is outlined over the dialog. Only
    for a window in front, since behind, every point belongs to whatever
    covers it.
    """
    frame = _client_frame(hwnd)
    (left, top), _size = frame
    dialogs = _OpenDialogs(hwnd)

    def read(index, element, control, name, identity, popup):
        box = client_box(element.bounding_rect(), frame)
        covered = False
        if box is not None and hit_test:
            centre = (left + (box[0] + box[2]) // 2,
                      top + (box[1] + box[3]) // 2)
            covered = not _on_top(element, centre, dialogs)
        return Found(index, name, control, True, identity=identity,
                     popup=popup, box=None if covered else box,
                     covered=covered)

    return _gather(hwnd, Controls(limit=limit), read)


# How far up from the element at a point to look for the control. Far enough
# for the text and image layers inside a web button.
_HIT_DEPTH = 16


def _on_top(element, point, dialogs=None):
    """Whether nothing else is on top of `element` at a screen point. True
    when that cannot be told, so a control is never hidden on a guess.

    The element UIA finds at the point settles it when it is the control or
    something inside it (on top), or something unrelated (covered). WHEN IT
    CONTAINS THE CONTROL, IT SETTLES NOTHING: Notepad's title-bar System menu
    is answered with the Notepad window, which covers nothing, and the grey
    backdrop of a WinUI ContentDialog with the unnamed pane that holds the
    whole window, over the toolbar and the dialog's own buttons alike. Then
    an open dialog decides (`dialogs`, an `_OpenDialogs`): a control outside
    it is shut out, and with none open the control is kept.
    """
    identity = element.runtime_id()
    if identity is None:
        return True
    try:
        hit = automation().element_from_point(*point)
        walker = automation().raw_walker()
    except (UiaError, OSError):
        return True
    on_top = None
    for depth in range(_HIT_DEPTH):
        try:
            current = hit.runtime_id()
            if depth == 0:
                on_top = current
            if current == identity:
                return True
            parent = walker.parent(hit)
        finally:
            hit.release()
        if parent is None:
            break
        hit = parent
    else:
        hit.release()
    if on_top is not None and _has_ancestor(element, on_top, walker):
        topmost = dialogs.topmost() if dialogs is not None else None
        if topmost is not None and not _has_ancestor(element, topmost, walker):
            _log_hit(element, point, "hidden, outside the open dialog, though")
            return False
        _log_hit(element, point, "kept, as its container")
        return True
    _log_hit(element, point, "hidden, as")
    return False


class _OpenDialogs:
    """The dialog open in a window, looked up once and only if asked: most
    pictures never need it."""

    def __init__(self, hwnd):
        self._hwnd = hwnd
        self._looked = False
        self._topmost = None

    def topmost(self):
        """The runtime id of `_topmost_dialog`, or None when there is none or
        the question cannot be asked. The same lookup as `look within dialog`,
        so the picture and the reading agree on which dialog is open."""
        if not self._looked:
            self._looked = True
            self._topmost = self._look()
            log(f"boxes: dialog open: {self._topmost is not None}")
        return self._topmost

    def _look(self):
        try:
            window = automation().element_from_handle(self._hwnd)
        except (UiaError, OSError):
            return None
        try:
            dialog = _topmost_dialog(window)
            if dialog is None:
                return None
            try:
                return dialog.runtime_id()
            finally:
                dialog.release()
        except (UiaError, OSError):
            return None
        finally:
            window.release()


# How far up from a control to look for what UIA found at its centre. Deeper
# than `_HIT_DEPTH`: this walk goes all the way to the window.
_ANCESTOR_DEPTH = 40


def _has_ancestor(element, identity, walker, depth=_ANCESTOR_DEPTH):
    """Whether the element with runtime id `identity` contains `element`, at
    most `depth` levels up."""
    return any(current.runtime_id() == identity
               for current in _ancestors(element, depth, walker))


def _log_hit(element, point, verdict):
    """Say what was on top of a control that was hidden, or kept only as its
    container. A wrong answer either way has nothing on screen to show why,
    so it is logged, at the cost of hit testing the point again, which only
    these two cases pay."""
    try:
        hit = automation().element_from_point(*point)
    except (UiaError, OSError):
        on_top = "nothing readable"
    else:
        try:
            on_top = (f"{CONTROL_TYPES.get(hit.control_type(), 'control')} "
                      f"'{hit.name()}'")
        finally:
            hit.release()
    log(f"boxes: {CONTROL_TYPES.get(element.control_type(), 'control')} "
        f"'{element.name()}' {verdict} {on_top} is on top at {point}")


def box_of(hwnd, index, expect=None):
    """Where the control the last reading numbered `index` is now, in client
    coordinates, or None. Read at the moment of use, since a scroll moves
    everything a reading saw."""
    frame = _client_frame(hwnd)
    return _with_element(
        hwnd, index, lambda live: client_box(live.bounding_rect(), frame),
        expect)


def _actionable(hwnd):
    """Yield (element, control type, name, runtime id) for each element a
    reading numbers. The identity is None for the rare element that has none.

    THE ONE DEFINITION OF THE NUMBERING. `read_window` hands the numbers out and
    `_with_element` looks them up again, so both walk this; two copies of the
    filter would let a number point at a different control on the way back.
    The caller releases each element it is given.

    REPEATS ARE DROPPED BY RUNTIME ID. While a Chromium <select> is open,
    FindAll returns the whole tree many times over: measured at 80 copies of a
    43-control page. Only kept elements are identified, so the extra call is
    paid on the handful that matter.

    AN UNNAMED CONTROL IS KEPT IF IT HAS A SIZE, because `see` outlines it
    with its number and the picture says what it is: an icon button with no
    label is the usual case. One with no size has nothing to show. The size is
    judged on screen rather than in the window, so scrolling it out of view
    does not renumber everything after it.

    THE POPUP MENUS THE WINDOW'S PROCESS HAS OPEN COME LAST (`popup_ids`),
    since they are windows of their own outside its tree. Last, so opening
    a menu leaves every number in the window as it was.

    Controls that hide themselves, such as a video player's, are not in the
    tree while hidden, so they have to be shown before they can be read.
    """
    seen = set()
    for root in [hwnd, *windows.menus_of(hwnd)]:
        yield from _walk(automation().element_from_handle(root), seen)


def popup_ids(hwnd):
    """The runtime ids of everything in the popup menus the window's process
    has open: what tells a menu's items from the window's own in a reading."""
    ids = set()
    for menu in windows.menus_of(hwnd):
        tree = automation().element_from_handle(menu)
        try:
            ids |= _descendant_ids(tree)
        finally:
            tree.release()
    return ids


def _walk(tree, seen):
    """`_actionable` for one root element, which it releases. `seen` holds
    the runtime ids met so far, across roots."""
    condition = automation().true_condition()
    array = tree.find_all(condition)
    try:
        for position in range(len(array)):
            element = array[position]
            control = element.control_type()
            name = element.name() if control in NUMBERED else ""
            identity = None
            keep = control in NUMBERED and (
                name or control == CONTROL_EDIT
                or _has_area(element.bounding_rect()))
            if keep:
                identity = element.runtime_id()
                if identity is not None:
                    keep = identity not in seen
                    seen.add(identity)
            if not keep:
                element.release()
                continue
            yield element, control, name, identity
    finally:
        array.release()
        tree.release()


# How much text one reading returns. A web page runs to tens of thousands of
# characters, and `containing` is the way to the part past the cap.
WINDOW_TEXT_LIMIT = 6000

# A value longer than this is shortened in a reading of the whole window, so
# one document in an edit box does not become the reading. Read by number, it
# is given in full.
_LINE_VALUE_LIMIT = 200

# How far above a text to look for the control whose name it repeats: a link,
# with a layer or two of markup between.
_HOLDER_DEPTH = 5


# A line break with the indentation either side of it. Web pages put markup
# indentation into names, which would otherwise arrive as runs of spaces.
_LINE_BREAK = re.compile(r"[ \t]*[\r\n\v\f\x1c-\x1e\x85\u2028\u2029]+\s*")


def _one_line(text, limit=None):
    """Text as a single line, so one control is one line of a reading.

    ONLY LINE BREAKS ARE FOLDED. Tabs and runs of spaces within a line are
    kept: a drive checking typed text has to count them, and folded, two tabs
    read as one space.
    """
    text = _LINE_BREAK.sub(" ", text).strip()
    if limit is not None and len(text) > limit:
        text = text[:limit] + "..."
    return text


def _text_of(element, limit):
    """(the control's text in at most `limit` characters, whether it has
    more). One more is asked for, since the text pattern does not say that it
    stopped, and counted as the UTF-16 units it counts in: an emoji is
    two."""
    words = element.text(limit + 1) or ""
    more = len(words.encode("utf-16-le", "surrogatepass")) // 2 > limit
    return words[:limit], more


def _line_for(element, budget, containing=None):
    """One element as a line of a window reading, the name it carried, and
    whether its text goes on past `budget`. The line is empty for an element
    with nothing to say. A long value is shortened to the part that holds
    `containing`.

    A DOCUMENT IS READ ONLY WHEN IT HAS NO CHILDREN. A RichEdit box is a
    childless document, and its text pattern is the only way to its words. A
    web page is a document too, whose text pattern returns the whole page, and
    its children are read one by one already.
    """
    control = element.control_type()
    if control in TEXTUAL or (control == CONTROL_DOCUMENT
                              and not element.has_children()):
        name = element.name()
        words, more = _text_of(element, budget)
        words = _one_line(words)
        if words and words != name.strip():
            return (f"{name}: {words}" if name else words), name, more
        return name, name, False
    if control not in ACTIONABLE and control != CONTROL_IMAGE:
        return "", "", False
    name = element.name()
    value = (None if element.is_password()
             else _shown_value(element, control))
    if not name and not value:
        return "", "", False
    line = CONTROL_TYPES.get(control, "control")
    if name:
        line += f" '{name}'"
    if value and value != name:
        shown = shortened(_one_line(value), _LINE_VALUE_LIMIT, containing)
        line += f", showing '{shown}'"
    return line, name, False


def read_text(hwnd, containing=None, limit=WINDOW_TEXT_LIMIT):
    """The words in a window, as a sighted person reads them off it.

    `look` leaves static text out, which is right for choosing what to press
    and wrong for checking what an app SAYS: an error message, a status line,
    a result. This is the other half.

    A LINK AND THE TEXT INSIDE IT ARE ONE LINE. Chromium exposes the text of a
    link as a child carrying the same words, so an element that repeats the
    name of the one before it is dropped when that one HOLDS it. Two side by
    side are two: a table's row of "0", "0", "5" is three cells. Repeats of the
    whole tree, which an open dropdown causes (see `_actionable`), are dropped
    by runtime id.
    """
    found = WindowText(limit, containing)
    # The last element that gave a line: its name, or its line for want of
    # one, and its runtime id.
    previous = holder = None
    seen = set()
    walker = None
    tree = automation().element_from_handle(hwnd)
    array = tree.find_all(automation().true_condition())
    try:
        for position in range(len(array)):
            element = array[position]
            try:
                line, name, more = _line_for(
                    element, SEARCHED_TEXT if containing
                    else max(found.room, 1), containing)
                if not line:
                    continue
                identity = element.runtime_id()
                if identity is not None:
                    if identity in seen:
                        continue
                    seen.add(identity)
                if line == previous and holder is not None:
                    walker = walker or automation().raw_walker()
                    if _has_ancestor(element, holder, walker, _HOLDER_DEPTH):
                        continue
                previous, holder = name or line, identity
                room = found.add(line)
                found.cut = found.cut or more
                if not room:
                    log(f"read_text: stopped at {limit} characters")
                    break
            finally:
                element.release()
        return found
    finally:
        array.release()
        tree.release()


def _holds_twice(value, words):
    """(value, words) with one of them dropped when they are the same text,
    one cut shorter: the longer is kept. A text box gives what it holds both
    ways, and Edge ends a long one's value well before its text."""
    if value and words:
        if words.lstrip().startswith(value.strip()):
            return None, words
        if value.lstrip().startswith(words.strip()):
            return value, ""
    return value, words


def _describe_whole(live, limit=CONTROL_TEXT_LIMIT):
    """Everything one control holds, for reading it by number: up to `limit`
    characters of its value, and of its text."""
    control = live.control_type()
    name = live.name()
    lines = [_naming(control, name)]
    if live.is_password():
        lines.append("It is a password field, so what is in it is not read.")
        return "\n".join(lines)
    value = _shown_value(live, control)
    words, more = _text_of(live, limit)
    if value and len(value) > limit:
        value, more = value[:limit], True
    # Only a text box: elsewhere a level of 5 is not the start of "50 items".
    if (control in (CONTROL_EDIT, CONTROL_DOCUMENT) and value
            and value.strip() != words.strip()):
        value, words = _holds_twice(value, words)
    if value:
        lines.append(f"Value: {value}")
    if words and words.strip() not in ("", (value or "").strip(), name.strip()):
        lines.append(f"Text: {words}")
    if more:
        lines.append(CUT_SHORT)
    if len(lines) == 1:
        lines.append("It holds no text beyond its name.")
    return "\n".join(lines)


def read_control(hwnd, index, expect=None, limit=CONTROL_TEXT_LIMIT):
    """Everything the element at `index` from the last reading holds, up to
    `limit` characters. `expect` is what the reading said that number was;
    see `_with_element`."""
    return _with_element(
        hwnd, index, lambda live: _describe_whole(live, limit), expect)


class _Unproved:
    """An action that applied, whose control has not agreed that it changed.

    Held so the state can be read ONCE more from a fresh tree. An application
    that REPLACES a control instead of updating it leaves the old reference
    answering with what it knew before, and "it did not take" invites a retry:
    a retried toggle that DID land is silently put back.
    """

    __slots__ = ("name", "was", "action")

    def __init__(self, name, acted):
        self.name = name
        self.was = acted.was
        self.action = acted.action

    def confirmed(self, now):
        action = self.action
        return (f"{action.verb} {self.name}, which now reads as "
                f"{action.words.get(now, now)}")

    def doubtful(self):
        action = self.action
        return (f"{action.verb} {self.name}, but it still reads as "
                f"{action.words.get(self.was, self.was)} {_SETTLE_FOR:.0f} "
                f"seconds later, so the command did not reach it. Doing it "
                f"again is the right answer here")

    def silent(self):
        """A state that never moved on a pattern that need not move. Kept
        short: the caller appends what focus and the window did."""
        action = self.action
        return (f"{action.verb} {self.name}, but it does not report being "
                f"{action.words.get(action.goal)}, and some web lists and "
                f"tables never do")

    def unreadable(self):
        return (f"{self.action.verb} {self.name}, and its state could not be "
                f"read afterwards")


def _judge(name, acted):
    """What to say about an action whose control reports its own state."""
    action = acted.action
    if acted.was is None:
        # The pattern applied but would not give up its state.
        return f"{action.verb} {name}", None
    if acted.changed:
        return (f"{action.verb} {name}, which now reads as "
                f"{action.words.get(acted.now, acted.now)}"), True
    if acted.now == action.goal:
        return f"{name} was already {action.words.get(acted.now, acted.now)}", True
    return _Unproved(name, acted)


def _operate(live, text):
    """Do the most specific thing the element will answer to.

    Returns either a (what_happened, landed) pair or an `_Unproved` for the
    caller to settle from a fresh reading.
    """
    name = live.name() or "the field"
    if text is not None:
        number = _number(text)
        level = live.range_value() if number is not None else None
        # A SLIDER'S LEVEL BEFORE ITS TEXT: Chromium gives a slider a value
        # pattern too, which takes the number as text and cannot say that the
        # slider moves only by its keys.
        if (level is not None and live.control_type() == _SLIDER
                and live.set_range_value(number)):
            _report_trackbar(live)
            return _read_back_level(live, name, number, level)
        if live.set_value(text):
            return _read_back(live, name, text)
        if level is not None and live.set_range_value(number):
            return _read_back_level(live, name, number, level)
        raise UiaError(
            f"{name} will not take text directly. Focus it and type instead."
        )
    # MOST SPECIFIC PATTERN FIRST. An option in a list also answers Invoke,
    # which reports success and does nothing.
    for attempt in (live.select, live.toggle):
        acted = attempt()
        if acted.applied:
            return _still_closed(live, _judge(name, acted))
    if _click_win32_button(live) or live.invoke():
        # A button has no state to read back, so this stays uncertain.
        return f"activated {name}", None
    acted = live.open_or_close()
    if acted.applied:
        return _judge(name, acted)
    # Focus is the fallback. IT IS NOT THE SAME AS TABBING TO IT: a screen
    # reader enters pass-through mode on a real Tab, not a programmatic focus,
    # so an arrow sent after this is still swallowed by browse mode.
    live.set_focus()
    return (f"could not press {name} directly, so moved focus to it. Keys "
            f"may still not reach it: only a real Tab makes a screen "
            f"reader pass them through", None)


def _still_closed(live, outcome):
    """`outcome`, saying so when the tree item it chose is closed: choosing
    one does not open it."""
    if isinstance(outcome, _Unproved) or live.control_type() != _TREE_ITEM:
        return outcome
    what, landed = outcome
    if live.state_of(EXPAND.pattern_id, EXPAND.state_slot) != 0:
        return outcome
    return f"{what}, and is still closed: the Right arrow key opens it", landed


def _number(text):
    try:
        return float(text)
    except (TypeError, ValueError):
        return None


def _read_back_level(live, name, number, was):
    """Judge a slider's SetValue by its level afterwards, waited on as
    `_read_back` waits. A web page that draws its own slider can take the
    call and stay at `was`, and one that moves in steps stops at the
    nearest."""
    deadline = time.monotonic() + _SETTLE_FOR
    while True:
        now = live.range_value()
        if now is not None and now == number:
            return f"set {name} to {number:g}, which it now reads", True
        if time.monotonic() >= deadline:
            break
        time.sleep(_SETTLE_POLL)
    if now is None:
        return f"set {name} to {number:g}", None
    if now != was:
        return f"set {name} to {number:g}, and it now reads {now:g}", True
    return (f"set {name} to {number:g}, but it still reads {now:g}. It may "
            f"move only by its keys: focus it and press the arrow keys"), None


def _read_back(live, name, text):
    """Judge a SetValue by the field's own value afterwards.

    SetValue alone proves nothing: a web page can keep showing its old text,
    and a field can trim or reformat what it is given. The value read back is
    what the control holds now. An empty or unreadable value is no evidence,
    since a password box answers that way whatever it holds.

    THE NEW VALUE IS WAITED ON, as a changed state is (see `_settled`).
    Chromium publishes it to UIA a moment after SetValue returns, so a single
    read answers with the OLD text and reports a field that took the value as
    one that refused it, which is the worst way to be wrong: the caller is
    told to stop by a step that worked. The cost is that a field which never
    reports the value, a password box, spends the whole budget before saying
    so, which is the right trade: a wrong verdict stops a run, a slow one
    does not.
    """
    # WinUI reports a line break as a bare CR.
    same = lambda s: s.replace("\r\n", "\n").replace("\r", "\n")
    deadline = time.monotonic() + _SETTLE_FOR
    while True:
        now = live.value()
        if now and same(now) == same(text):
            return f"put the text into {name}, which now reads it", True
        if time.monotonic() >= deadline:
            break
        time.sleep(_SETTLE_POLL)
    if not now:
        return f"put the text into {name}", None
    shown = now if len(now) <= _FOCUS_VALUE_LIMIT else (
        now[:_FOCUS_VALUE_LIMIT] + "...")
    return f"put the text into {name}, but it now reads '{shown}'", None


_BM_CLICK = 0x00F5
_SMTO_ABORTIFHUNG = 0x0002
_CLICK_WAIT_MS = 1000
_WM_HSCROLL = 0x0114
_WM_VSCROLL = 0x0115
_TB_THUMBPOSITION = 4
_TB_ENDTRACK = 8
_TBM_GETPOS = 0x0400
_TBS_VERT = 0x0002
_GWL_STYLE = -16
_GA_PARENT = 1


def _click_win32_button(live):
    """Press a classic Win32 push button with BM_CLICK. Returns False for
    anything else, which goes on to Invoke.

    INVOKE ON A WIN32 BUTTON CAN FOCUS IT WITHOUT PRESSING IT: on the Windows
    attachment prompt ("File Download"), Invoke leaves focus on Open and the
    prompt up, where BM_CLICK answers it. A check box or a radio button never
    reaches here: Toggle and Select come first.

    SENT AND WAITED FOR, with a time limit. Posted, the click loses to the
    UIA focus reads `activate` makes straight after; sent, it lands every
    time. The limit is for a button that opens a modal dialog: its handler
    runs the dialog's loop, and a plain send would not return until that
    dialog closed. The click has happened by then either way.
    """
    hwnd = live.native_handle()
    if not hwnd:
        return False
    try:
        buffer = ctypes.create_unicode_buffer(32)
        _user32.GetClassNameW(hwnd, buffer, len(buffer))
        if buffer.value.lower() != "button":
            return False
        result = ctypes.c_size_t()
        _user32.SendMessageTimeoutW(hwnd, _BM_CLICK, 0, 0, _SMTO_ABORTIFHUNG,
                                    _CLICK_WAIT_MS, byref(result))
        return True
    except OSError:
        return False


def _report_trackbar(live):
    """Tell a Win32 trackbar's window that it has moved, as a drag does.

    SETVALUE MOVES THE THUMB AND TELLS NOBODY: the trackbar reads as the new
    level while the app still acts on the old one. The app learns of a move
    from the scroll messages a trackbar sends its parent, so those are sent
    for it. Does nothing for any other slider."""
    hwnd = live.native_handle()
    if not hwnd:
        return
    buffer = ctypes.create_unicode_buffer(128)
    _user32.GetClassNameW(hwnd, buffer, len(buffer))
    # Within the name: Windows Forms wraps it in a name of its own.
    if "msctls_trackbar32" not in buffer.value.lower():
        return
    position = ctypes.c_size_t()
    if not _user32.SendMessageTimeoutW(
            hwnd, _TBM_GETPOS, 0, 0, _SMTO_ABORTIFHUNG, _CLICK_WAIT_MS,
            byref(position)):
        return
    vertical = _user32.GetWindowLongW(hwnd, _GWL_STYLE) & _TBS_VERT
    parent = _user32.GetAncestor(hwnd, _GA_PARENT)
    for code in (_TB_THUMBPOSITION | (position.value & 0xFFFF) << 16,
                 _TB_ENDTRACK):
        _user32.SendMessageTimeoutW(
            parent, _WM_VSCROLL if vertical else _WM_HSCROLL, code, hwnd,
            _SMTO_ABORTIFHUNG, _CLICK_WAIT_MS, byref(ctypes.c_size_t()))


class Renumbered(UiaError):
    """The number now names a different control from the one the reading gave
    it, so nothing was done."""


def _naming(control, name):
    role = CONTROL_TYPES.get(control, "control")
    return f"the {role} '{name}'" if name else f"an unnamed {role}"


def _with_element(hwnd, index, work, expect=None):
    """Find the element the last reading numbered `index` and do `work` on it.

    Looked up again on every call: a pointer taken on another thread is not
    usable here.

    `expect` is the (control type, name) the reading gave that number. A page
    that is still loading renumbers the list, so a number can point at a
    different control by the time it is used; checked in the same walk as the
    work, there is no gap for the page to change in between.

    A CONTROL THAT HAS ONLY MOVED IS FOLLOWED. When the number now names
    something else, the rest of the walk is searched, and if exactly one
    control matches `expect` the work is done on that. Refusing sends the model
    back to look, and it often retries the same number instead, each attempt
    announced to the user. Two matches, or none, are still refused.
    """
    walked = []
    walk = _actionable(hwnd)
    try:
        for element, control, name, _identity in walk:
            walked.append((element, control, name))
            if len(walked) == index and (
                    expect is None or same_control(expect, control, name)):
                return work(element)
        if expect is None or not walked:
            raise UiaError(
                f"There is no element {index} on screen now. Look again."
            )
        matches = [element for element, control, name in walked
                   if same_control(expect, control, name)]
        if len(matches) == 1:
            return work(matches[0])
        if index <= len(walked):
            _, control, name = walked[index - 1]
            now = f"is now {_naming(control, name)}"
        else:
            now = "there is no such number now"
        where = ("there are several of those now" if matches
                 else "it is not in the window any more")
        raise Renumbered(
            f"Nothing was done. Number {index} was {_naming(*expect)} when "
            f"you last looked, {now}, and {where}. Look again and use the "
            f"new number."
        )
    finally:
        walk.close()
        for element, _control, _name in walked:
            element.release()


def act_on(hwnd, index, text=None, expect=None):
    """Operate the element at `index` from the last reading, or set its text.
    `expect` is what the reading said that number was; see `_with_element`.

    Returns (what_happened, landed). True: the control itself reports the
    state it ended in. None: nothing could be learnt, so the caller falls back
    to whatever else it can watch. False: the control still reads as it did
    before AND had to move if the command arrived (`_Action.must_change`), the one
    case where doing it again is right. NEVER COLLAPSE False INTO None OR THE
    REVERSE: `reports.outcome` tells Claude to retry on one and not on the other.
    """
    outcome = _with_element(hwnd, index, lambda live: _operate(live, text),
                            expect)
    if not isinstance(outcome, _Unproved):
        return outcome
    try:
        now = _with_element(
            hwnd, index,
            lambda live: live.state_of(outcome.action.pattern_id,
                                       outcome.action.state_slot),
            expect,
        )
    except (UiaError, OSError):
        # The control is not where it was, so something moved.
        return outcome.unreadable(), None
    if now is None:
        return outcome.unreadable(), None
    if now != outcome.was:
        return outcome.confirmed(now), True
    if not outcome.action.must_change:
        # Not evidence either way, so the caller falls back to focus and the
        # window, which is how a button is judged. See `_Action`.
        return outcome.silent(), None
    return outcome.doubtful(), False


def focus_on(hwnd, index, expect=None):
    """Put keyboard focus on the element at `index` from the last reading,
    and say which it is. `expect` is what the reading said that number was;
    see `_with_element`."""
    def focus(live):
        live.set_focus()
        return _naming(live.control_type(), live.name())

    return _with_element(hwnd, index, focus, expect)
