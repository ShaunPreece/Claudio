"""Windows' dark theme (`ui.dark_mode`), on the real Windows controls. wx
stays on its Light appearance (window_chrome.use_light_native_controls) and
only the painting and colours change, so every control keeps the class and style that screen
readers take its role and state from:

- checkboxes and radio buttons: drawn by Painter, a WM_PAINT subclass;
- push buttons and list boxes: Windows' DarkMode_Explorer theme;
- text fields, drop-downs and spin boxes: DarkMode_CFD and our field colours;
- panels, labels and group boxes: our colours;
- popup menus: the process's preferred app mode (set_theme), with wx's own
  menu background taken off each one as it opens (theme_popup_menus);
- the main window's menu bar and status bar: drawn by Painter (theme_frame).

NEVER SetForegroundColour ON A wx.CheckBox OR wx.RadioButton. wx then gives it
BS_OWNERDRAW, and every screen reader meets a push button with no checked
state, which is why wx's own dark appearance is not used.
"""

import ctypes
import sys
from ctypes import wintypes

import wx

from applog import log
from ui import window_chrome
from win import subclass


# The conversation's dark palette (transcript_base.PALETTES): the panel
# matches the page round the conversation, and the text, field and disabled
# colours are its text, field and meta colours, all at least 7:1 on BG.
BG = window_chrome.PANEL_BG["dark"]
TEXT = (0xE6, 0xE9, 0xEE)
FIELD = (0x0F, 0x12, 0x16)
DISABLED_TEXT = (0x9F, 0xA9, 0xB7)
# A field's border: 3.9:1 on BG, above the 3:1 WCAG asks of a control's edge.
EDGE = (0x70, 0x76, 0x80)
# The tabs behind the selected one, a step lighter than BG.
TAB = (0x24, 0x28, 0x2F)
# A menu bar item that is hot or open: TEXT on it is 11:1.
HOT = (0x33, 0x39, 0x42)

_dark = False


def set_theme(dark):
    """Popup menus change at once; each dialog reads it as it is shown."""
    global _dark
    _dark = dark
    _set_menu_mode(_dark)


def theme_frame(frame):
    """Bring a frame's menu bar and status bar to the current theme. Call once
    both exist, and again after set_theme. Their painters stay attached in
    light too, passing every message through, so the theme can change while
    the window is open."""
    painter = _painter()
    hwnd = frame.GetHandle()
    painter.attach_menu_bar(hwnd)
    painter.attach_popup_menus(hwnd)
    status = frame.GetStatusBar()
    if status:
        painter.attach_status(status.GetHandle())
        _user32.RedrawWindow(status.GetHandle(), None, None, _RDW_REPAINT)
    _user32.DrawMenuBar(hwnd)
    _user32.RedrawWindow(hwnd, None, None, _RDW_REPAINT)


def theme_live_controls(windows):
    """A null theme name hands a control back to Windows' default theme."""
    for window in windows:
        handle = window.GetHandle()
        _set_theme(handle, "DarkMode_Explorer" if _dark else None)
        if isinstance(window, wx.TextCtrl):
            _painter().attach_edge(handle)
        _user32.RedrawWindow(handle, None, None, _RDW_REPAINT)


def theme_popup_menus(window):
    """wx gives every menu a near-white background brush (MENUINFO hbrBack), and
    the dark menu theme paints each item that is not highlighted with it,
    under light text: unreadable. The brush is taken off at WM_INITMENUPOPUP,
    before the menu is drawn, which covers menus rebuilt while the window is
    open. A photograph through PrintWindow does not show the fault: only the
    screen does."""
    _painter().attach_popup_menus(window.GetHandle())


def _set_menu_mode(dark):
    """Popup menus, the window menu and every context menu in the process
    follow its preferred app mode: uxtheme's SetPreferredAppMode (ordinal 135
    from Windows 10 1903) and FlushMenuThemes (136). Undocumented, but what
    Windows' own apps use, and nothing else depends on it: no control here
    allows itself the dark mode it unlocks."""
    if sys.getwindowsversion().build < 18362:
        return
    try:
        set_preferred_app_mode = _uxtheme[135]
        set_preferred_app_mode.argtypes = (ctypes.c_int,)
        set_preferred_app_mode(_FORCE_DARK if dark else _DEFAULT_MODE)
        _uxtheme[136]()
    except (AttributeError, OSError) as exc:
        # Without these ordinals the popup menus stay light in the dark theme.
        _log_once(f"dark_mode menus: {type(exc).__name__}: {exc}")


def apply(top):
    """Controls added after it are left light."""
    if not _dark:
        return
    window_chrome.apply_dark_titlebar(top, True)
    pending = [top]
    while pending:
        window = pending.pop()
        _darken(window)
        pending.extend(window.GetChildren())


def _colour(window, foreground, background):
    window.SetForegroundColour(wx.Colour(*foreground))
    window.SetBackgroundColour(wx.Colour(*background))


def _darken(window):
    handle = window.GetHandle()
    if isinstance(window, (wx.CheckBox, wx.RadioButton)):
        _painter().attach_check(handle)
    elif isinstance(window, wx.Button):
        _set_theme(handle, "DarkMode_Explorer")
    elif isinstance(window, (wx.StaticText, wx.StaticBox)):
        # A group box keeps BS_GROUPBOX: wx draws its frame and label itself
        # once it has a colour, and the style is what makes it a grouping.
        _colour(window, TEXT, BG)
    elif isinstance(window, wx.ListBox):
        _set_theme(handle, "DarkMode_Explorer")
        _colour(window, TEXT, FIELD)
    elif isinstance(window, wx.TextCtrl) and window.IsMultiLine():
        # DarkMode_CFD leaves a multiline field's scroll bar light when there
        # is nothing to scroll; DarkMode_Explorer darkens every scroll bar but
        # draws the border white, so the border is ours.
        _set_theme(handle, "DarkMode_Explorer")
        _painter().attach_edge(handle)
        _colour(window, TEXT, FIELD)
    elif isinstance(window, (wx.TextCtrl, wx.Choice, wx.ComboBox, wx.SpinCtrl)):
        _set_theme(handle, "DarkMode_CFD")
        _colour(window, TEXT, FIELD)
    elif isinstance(window, wx.Notebook):
        _painter().attach_tabs(handle)
        window.SetBackgroundColour(wx.Colour(*BG))
    elif isinstance(window, (wx.Panel, wx.TopLevelWindow)):
        window.SetBackgroundColour(wx.Colour(*BG))


# ---- Win32 ------------------------------------------------------------------

_LRESULT = subclass.LRESULT


class _PAINTSTRUCT(ctypes.Structure):
    _fields_ = [("hdc", wintypes.HDC), ("fErase", wintypes.BOOL),
                ("rcPaint", wintypes.RECT), ("fRestore", wintypes.BOOL),
                ("fIncUpdate", wintypes.BOOL), ("rgbReserved", ctypes.c_byte * 32)]


_user32 = ctypes.WinDLL("user32")
_gdi32 = ctypes.WinDLL("gdi32")
_uxtheme = ctypes.WinDLL("uxtheme")

_user32.SendMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
_user32.SendMessageW.restype = _LRESULT
_user32.GetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int)
_user32.GetWindowLongW.restype = wintypes.LONG
_user32.GetClientRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
_user32.BeginPaint.argtypes = (wintypes.HWND, ctypes.POINTER(_PAINTSTRUCT))
_user32.BeginPaint.restype = wintypes.HDC
_user32.EndPaint.argtypes = (wintypes.HWND, ctypes.POINTER(_PAINTSTRUCT))
_user32.FillRect.argtypes = (wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.HBRUSH)
_user32.DrawTextW.argtypes = (wintypes.HDC, wintypes.LPCWSTR, ctypes.c_int,
                              ctypes.POINTER(wintypes.RECT), wintypes.UINT)
_user32.DrawFocusRect.argtypes = (wintypes.HDC, ctypes.POINTER(wintypes.RECT))
_user32.GetWindowTextLengthW.argtypes = (wintypes.HWND,)
_user32.GetWindowTextW.argtypes = (wintypes.HWND, wintypes.LPWSTR, ctypes.c_int)
_user32.RedrawWindow.argtypes = (wintypes.HWND, ctypes.c_void_p, ctypes.c_void_p, wintypes.UINT)
_user32.GetWindowRect.argtypes = (wintypes.HWND, ctypes.POINTER(wintypes.RECT))
_user32.GetWindowDC.argtypes = (wintypes.HWND,)
_user32.GetWindowDC.restype = wintypes.HDC
_user32.ReleaseDC.argtypes = (wintypes.HWND, wintypes.HDC)
_user32.FrameRect.argtypes = (wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.HBRUSH)
_user32.GetFocus.restype = wintypes.HWND
_user32.InvalidateRect.argtypes = (wintypes.HWND, ctypes.c_void_p, wintypes.BOOL)
_user32.IsWindowEnabled.argtypes = (wintypes.HWND,)
_user32.GetDpiForWindow.argtypes = (wintypes.HWND,)
_user32.GetDpiForWindow.restype = wintypes.UINT
_gdi32.CreateSolidBrush.argtypes = (wintypes.COLORREF,)
_gdi32.CreateSolidBrush.restype = wintypes.HBRUSH
_gdi32.SelectObject.argtypes = (wintypes.HDC, wintypes.HGDIOBJ)
_gdi32.SelectObject.restype = wintypes.HGDIOBJ
_gdi32.SetBkMode.argtypes = (wintypes.HDC, ctypes.c_int)
_gdi32.SetTextColor.argtypes = (wintypes.HDC, wintypes.COLORREF)
_uxtheme.OpenThemeDataForDpi.argtypes = (wintypes.HWND, wintypes.LPCWSTR, wintypes.UINT)
_uxtheme.OpenThemeDataForDpi.restype = wintypes.HANDLE
_uxtheme.CloseThemeData.argtypes = (wintypes.HANDLE,)
_uxtheme.GetThemePartSize.argtypes = (wintypes.HANDLE, wintypes.HDC, ctypes.c_int, ctypes.c_int,
                                      ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(wintypes.SIZE))
_uxtheme.DrawThemeBackground.argtypes = (wintypes.HANDLE, wintypes.HDC, ctypes.c_int, ctypes.c_int,
                                         ctypes.POINTER(wintypes.RECT), ctypes.c_void_p)
_uxtheme.SetWindowTheme.argtypes = (wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR)
_user32.DrawMenuBar.argtypes = (wintypes.HWND,)
_user32.GetMenuStringW.argtypes = (wintypes.HMENU, wintypes.UINT, wintypes.LPWSTR,
                                   ctypes.c_int, wintypes.UINT)
_user32.MapWindowPoints.argtypes = (wintypes.HWND, wintypes.HWND, ctypes.c_void_p, wintypes.UINT)
_user32.GetParent.argtypes = (wintypes.HWND,)
_user32.GetParent.restype = wintypes.HWND
_user32.IsZoomed.argtypes = (wintypes.HWND,)

_GWL_STYLE, _GWL_EXSTYLE = -16, -20
_WS_EX_CLIENTEDGE = 0x0200
_WM_NCPAINT = 0x0085
_RDW_REPAINT = 0x0001 | 0x0004 | 0x0400  # RDW_INVALIDATE | RDW_ERASE | RDW_FRAME
BS_TYPEMASK = 0x0F
_RADIO_TYPES = (4, 9)  # BS_RADIOBUTTON, BS_AUTORADIOBUTTON
_BM_GETCHECK, _BM_GETSTATE = 0x00F0, 0x00F2
_BST_CHECKED, _BST_INDETERMINATE = 1, 2
_BST_PUSHED, _BST_FOCUS, _BST_HOT = 0x0004, 0x0008, 0x0200
_WM_PAINT, _WM_ERASEBKGND, _WM_PRINTCLIENT = 0x000F, 0x0014, 0x0318
_WM_GETFONT, _WM_NCDESTROY, _WM_THEMECHANGED = 0x0031, 0x0082, 0x031A
_WM_UPDATEUISTATE, _WM_QUERYUISTATE = 0x0128, 0x0129
_UISF_HIDEFOCUS, _UISF_HIDEACCEL = 0x1, 0x2
_BP_RADIOBUTTON, _BP_CHECKBOX = 2, 3
_TS_DRAW = 2
_DT_LEFT, _DT_VCENTER, _DT_SINGLELINE = 0x0, 0x4, 0x20
_DT_CALCRECT, _DT_HIDEPREFIX = 0x400, 0x100000
_TRANSPARENT = 1
_TCM_GETITEMCOUNT, _TCM_GETITEMRECT, _TCM_GETCURSEL = 0x1304, 0x130A, 0x130B
_TCM_GETITEMW, _TCM_ADJUSTRECT = 0x133C, 0x1328
_TCIF_TEXT = 0x0001
_DT_CENTER = 0x1
_DT_NOPREFIX, _DT_END_ELLIPSIS = 0x800, 0x8000
_DEFAULT_MODE, _FORCE_DARK = 0, 2  # uxtheme's PreferredAppMode
_WM_NCACTIVATE = 0x0086
# Sent to a window as Windows draws its menu bar, before the theme does.
# Undocumented; Notepad++ and Windows' own apps answer them to darken it.
_WM_UAHDRAWMENU, _WM_UAHDRAWMENUITEM = 0x0091, 0x0092
_OBJID_MENU = -3
_MF_BYPOSITION = 0x400
_WM_INITMENUPOPUP = 0x0117
_MIM_BACKGROUND = 0x2
_ODS_SELECTED, _ODS_GRAYED, _ODS_DISABLED = 0x1, 0x2, 0x4
_ODS_HOTLIGHT, _ODS_NOACCEL = 0x40, 0x100
_SB_GETTEXTW, _SB_GETPARTS, _SB_GETRECT, _SB_GETTEXTLENGTHW = 0x40D, 0x406, 0x40A, 0x40C
_SBARS_SIZEGRIP = 0x0100


class _TCITEMW(ctypes.Structure):
    _fields_ = [("mask", wintypes.UINT), ("dwState", wintypes.DWORD),
                ("dwStateMask", wintypes.DWORD), ("pszText", wintypes.LPWSTR),
                ("cchTextMax", ctypes.c_int), ("iImage", ctypes.c_int),
                ("lParam", wintypes.LPARAM)]


class _MENUBARINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("rcBar", wintypes.RECT),
                ("hMenu", wintypes.HMENU), ("hwndMenu", wintypes.HWND),
                ("focused", wintypes.BOOL)]


class _DRAWITEMSTRUCT(ctypes.Structure):
    _fields_ = [("CtlType", wintypes.UINT), ("CtlID", wintypes.UINT),
                ("itemID", wintypes.UINT), ("itemAction", wintypes.UINT),
                ("itemState", wintypes.UINT), ("hwndItem", wintypes.HWND),
                ("hDC", wintypes.HDC), ("rcItem", wintypes.RECT),
                ("itemData", ctypes.c_size_t)]


class _UAHMENU(ctypes.Structure):
    _fields_ = [("hmenu", wintypes.HMENU), ("hdc", wintypes.HDC),
                ("dwFlags", wintypes.DWORD)]


class _UAHDRAWMENUITEM(ctypes.Structure):
    # The item's metrics follow iPosition (52 bytes); nothing here reads them.
    _fields_ = [("dis", _DRAWITEMSTRUCT), ("um", _UAHMENU),
                ("iPosition", ctypes.c_int)]


class _MENUINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("fMask", wintypes.DWORD),
                ("dwStyle", wintypes.DWORD), ("cyMax", wintypes.UINT),
                ("hbrBack", wintypes.HBRUSH), ("dwContextHelpID", wintypes.DWORD),
                ("dwMenuData", ctypes.c_size_t)]


_user32.GetMenuBarInfo.argtypes = (wintypes.HWND, wintypes.LONG, wintypes.LONG,
                                   ctypes.POINTER(_MENUBARINFO))
_user32.SetMenuInfo.argtypes = (wintypes.HMENU, ctypes.POINTER(_MENUINFO))


def _colorref(rgb):
    r, g, b = rgb
    return r | (g << 8) | (b << 16)


def _set_theme(hwnd, name):
    _uxtheme.SetWindowTheme(hwnd, name, None)


def window_style(hwnd):
    return _user32.GetWindowLongW(hwnd, _GWL_STYLE)


def _menu_bar_rect(hwnd):
    """The menu bar in the window's own coordinates, those of GetWindowDC,
    or None when it has none."""
    info = _MENUBARINFO(cbSize=ctypes.sizeof(_MENUBARINFO))
    if not _user32.GetMenuBarInfo(hwnd, _OBJID_MENU, 0, ctypes.byref(info)):
        return None
    window = wintypes.RECT()
    _user32.GetWindowRect(hwnd, ctypes.byref(window))
    bar = info.rcBar
    return wintypes.RECT(bar.left - window.left, bar.top - window.top,
                         bar.right - window.left, bar.bottom - window.top)


_the_painter = None

# The painter runs on every paint, so an error that recurs is logged once.
_logged = set()


def _log_once(line):
    if line not in _logged:
        _logged.add(line)
        log(line)


def _painter():
    global _the_painter
    if _the_painter is None:
        _the_painter = Painter()
    return _the_painter


class Painter:
    """Paints what no dark theme does, through window subclasses that leave
    each control's class and style alone, so the control a screen reader
    meets is unchanged. Every message not painted here goes to the control,
    so the keyboard, the mouse, BM_GETCHECK and what it exposes to assistive
    technology are Windows' own.

    Checkboxes and radio buttons: the box is the dark theme's own glyph
    (DarkMode_Explorer), drawn by DrawThemeBackground; the label is ours,
    because no Windows theme draws a checkbox label in a light colour.

    Field borders: drawn over the theme's after each WM_NCPAINT.

    Notebook tabs: the whole tab control, which no dark theme covers. It stays
    a SysTabControl32, so it is still announced as a page tab list.

    The menu bar: its background and items, through the messages Windows
    sends the frame as it draws the bar. It stays the window's real menu, so
    Alt and the menu keys are Windows' own.

    The status bar: the whole control, from the text it holds. It stays a
    msctls_statusbar32 holding plain text (never SBT_OWNERDRAW, which would
    hide the text from SB_GETTEXT), because that is what a screen reader's
    status bar key reads. SB_SETBKCOLOR is no substitute: on an unthemed bar
    it leaves the text black. NVDA+End missing a maximised window's status bar
    is not this painting but an auto-hidden taskbar, under NVDA 2026.2 (fixed
    in 2026.3). These two paint only while the theme is dark."""

    _CHECK, _EDGE, _TABS, _MENU_BAR, _STATUS, _POPUP_MENUS = 1, 2, 3, 4, 5, 6

    def __init__(self):
        self._brush = _gdi32.CreateSolidBrush(_colorref(BG))
        self._edge_brush = _gdi32.CreateSolidBrush(_colorref(EDGE))
        self._field_brush = _gdi32.CreateSolidBrush(_colorref(FIELD))
        self._tab_brush = _gdi32.CreateSolidBrush(_colorref(TAB))
        self._hot_brush = _gdi32.CreateSolidBrush(_colorref(HOT))
        self._grip_brush = _gdi32.CreateSolidBrush(_colorref(DISABLED_TEXT))
        self._themes = {}
        self._attached = set()
        self._comctl = subclass.comctl32()
        # One callback for every control, held for as long as the painter.
        self._proc = subclass.SUBCLASSPROC(self._on_message)

    def attach_check(self, hwnd):
        _set_theme(hwnd, "DarkMode_Explorer")
        self._attach(hwnd, self._CHECK)

    def attach_tabs(self, hwnd):
        self._attach(hwnd, self._TABS)

    def attach_edge(self, hwnd):
        self._attach(hwnd, self._EDGE)

    def attach_menu_bar(self, hwnd):
        self._attach(hwnd, self._MENU_BAR)

    def attach_status(self, hwnd):
        self._attach(hwnd, self._STATUS)

    def attach_popup_menus(self, hwnd):
        self._attach(hwnd, self._POPUP_MENUS)

    def _attach(self, hwnd, kind):
        if (hwnd, kind) in self._attached:
            return
        self._comctl.SetWindowSubclass(hwnd, self._proc, kind, 0)
        self._attached.add((hwnd, kind))
        _user32.RedrawWindow(hwnd, None, None, _RDW_REPAINT)

    def _theme(self, hwnd):
        theme = self._themes.get(hwnd)
        if not theme:
            theme = _uxtheme.OpenThemeDataForDpi(hwnd, "Button", _user32.GetDpiForWindow(hwnd))
            self._themes[hwnd] = theme
        return theme

    def _forget_theme(self, hwnd):
        theme = self._themes.pop(hwnd, None)
        if theme:
            _uxtheme.CloseThemeData(theme)

    def _on_message(self, hwnd, msg, wparam, lparam, kind, _ref):
        try:
            if msg == _WM_NCDESTROY:
                self._forget_theme(hwnd)
                self._attached.discard((hwnd, kind))
                self._comctl.RemoveWindowSubclass(hwnd, self._proc, kind)
            elif kind == self._MENU_BAR:
                if _dark:
                    result = self._on_menu_bar(hwnd, msg, wparam, lparam)
                    if result is not None:
                        return result
            elif kind == self._POPUP_MENUS:
                if _dark and msg == _WM_INITMENUPOPUP:
                    # A null brush leaves the background to the menu theme.
                    info = _MENUINFO(cbSize=ctypes.sizeof(_MENUINFO), fMask=_MIM_BACKGROUND)
                    _user32.SetMenuInfo(wparam, ctypes.byref(info))
            elif kind == self._STATUS and not _dark:
                pass
            elif kind == self._EDGE:
                if _dark and msg == _WM_NCPAINT:
                    result = self._comctl.DefSubclassProc(hwnd, msg, wparam, lparam)
                    self._paint_edge(hwnd)
                    return result
            elif msg == _WM_PAINT:
                ps = _PAINTSTRUCT()
                hdc = _user32.BeginPaint(hwnd, ctypes.byref(ps))
                try:
                    self._paint_kind(kind, hwnd, hdc)
                finally:
                    _user32.EndPaint(hwnd, ctypes.byref(ps))
                return 0
            elif msg == _WM_PRINTCLIENT:
                self._paint_kind(kind, hwnd, wparam)
                return 0
            elif msg == _WM_ERASEBKGND:
                # WM_PAINT fills the whole client area; erasing first flickers.
                return 1
            elif msg == _WM_UPDATEUISTATE:
                # The focus rectangle and the mnemonic underline are drawn
                # here, so a change to whether they show needs a repaint.
                result = self._comctl.DefSubclassProc(hwnd, msg, wparam, lparam)
                _user32.InvalidateRect(hwnd, None, False)
                return result
            elif msg == _WM_THEMECHANGED:
                self._forget_theme(hwnd)
        except Exception as exc:  # an exception cannot cross back into Windows
            _log_once(f"dark_mode painter: {type(exc).__name__}: {exc}")
        return self._comctl.DefSubclassProc(hwnd, msg, wparam, lparam)

    def _paint_kind(self, kind, hwnd, hdc):
        if kind == self._TABS:
            self._paint_tabs(hwnd, hdc)
        elif kind == self._STATUS:
            self._paint_status(hwnd, hdc)
        else:
            self._paint(hwnd, hdc)

    def _on_menu_bar(self, hwnd, msg, wparam, lparam):
        """The frame's messages that draw its menu bar; None passes one on."""
        if msg == _WM_UAHDRAWMENU:
            menu = ctypes.cast(lparam, ctypes.POINTER(_UAHMENU)).contents
            bar = _menu_bar_rect(hwnd)
            if bar:
                _user32.FillRect(menu.hdc, ctypes.byref(bar), self._brush)
            return 0
        if msg == _WM_UAHDRAWMENUITEM:
            self._paint_menu_item(ctypes.cast(lparam, ctypes.POINTER(_UAHDRAWMENUITEM)).contents)
            return 0
        if msg in (_WM_NCPAINT, _WM_NCACTIVATE):
            result = self._comctl.DefSubclassProc(hwnd, msg, wparam, lparam)
            self._paint_menu_line(hwnd)
            return result
        return None

    def _paint_menu_item(self, draw):
        state = draw.dis.itemState
        hdc = draw.um.hdc
        item = draw.dis.rcItem
        buffer = ctypes.create_unicode_buffer(256)
        _user32.GetMenuStringW(draw.um.hmenu, draw.iPosition, buffer, len(buffer), _MF_BYPOSITION)
        hot = state & (_ODS_HOTLIGHT | _ODS_SELECTED)
        _user32.FillRect(hdc, ctypes.byref(item), self._hot_brush if hot else self._brush)
        flags = _DT_CENTER | _DT_VCENTER | _DT_SINGLELINE
        if state & _ODS_NOACCEL:
            flags |= _DT_HIDEPREFIX
        _gdi32.SetBkMode(hdc, _TRANSPARENT)
        grey = state & (_ODS_GRAYED | _ODS_DISABLED)
        _gdi32.SetTextColor(hdc, _colorref(DISABLED_TEXT if grey else TEXT))
        _user32.DrawTextW(hdc, buffer.value, -1, ctypes.byref(item), flags)

    def _paint_menu_line(self, hwnd):
        """The light line Windows draws between the menu bar and the client
        area, outside every rectangle the menu bar messages hand over."""
        if not _menu_bar_rect(hwnd):
            return
        client = wintypes.RECT()
        _user32.GetClientRect(hwnd, ctypes.byref(client))
        _user32.MapWindowPoints(hwnd, None, ctypes.byref(client), 2)
        window = wintypes.RECT()
        _user32.GetWindowRect(hwnd, ctypes.byref(window))
        top = client.top - window.top
        line = wintypes.RECT(client.left - window.left, top - 1,
                             client.right - window.left, top)
        hdc = _user32.GetWindowDC(hwnd)
        try:
            _user32.FillRect(hdc, ctypes.byref(line), self._brush)
        finally:
            _user32.ReleaseDC(hwnd, hdc)

    def _paint_status(self, hwnd, hdc):
        """BG, a line in EDGE along the top and between fields, each field's
        text in TEXT, and the size grip as dots when the window is not
        maximised."""
        rect = wintypes.RECT()
        _user32.GetClientRect(hwnd, ctypes.byref(rect))
        _user32.FillRect(hdc, ctypes.byref(rect), self._brush)
        top = wintypes.RECT(rect.left, rect.top, rect.right, rect.top + 1)
        _user32.FillRect(hdc, ctypes.byref(top), self._edge_brush)

        scale = _user32.GetDpiForWindow(hwnd) / 96
        pad = round(4 * scale)
        font = _user32.SendMessageW(hwnd, _WM_GETFONT, 0, 0)
        old_font = _gdi32.SelectObject(hdc, font) if font else None
        _gdi32.SetBkMode(hdc, _TRANSPARENT)
        _gdi32.SetTextColor(hdc, _colorref(TEXT))
        parts = _user32.SendMessageW(hwnd, _SB_GETPARTS, 0, 0)
        for index in range(parts):
            part = wintypes.RECT()
            _user32.SendMessageW(hwnd, _SB_GETRECT, index, ctypes.addressof(part))
            length = _user32.SendMessageW(hwnd, _SB_GETTEXTLENGTHW, index, 0) & 0xFFFF
            if length:
                buffer = ctypes.create_unicode_buffer(length + 1)
                _user32.SendMessageW(hwnd, _SB_GETTEXTW, index, ctypes.addressof(buffer))
                # A tab in a field's text is the control's own alignment code.
                text = buffer.value.replace("\t", " ").strip()
                label = wintypes.RECT(part.left + pad, part.top, part.right - pad, part.bottom)
                _user32.DrawTextW(hdc, text, -1, ctypes.byref(label),
                                  _DT_LEFT | _DT_VCENTER | _DT_SINGLELINE
                                  | _DT_NOPREFIX | _DT_END_ELLIPSIS)
            if index < parts - 1:
                gap = wintypes.RECT(part.right, part.top + pad // 2,
                                    part.right + 1, part.bottom - pad // 2)
                _user32.FillRect(hdc, ctypes.byref(gap), self._edge_brush)
        if old_font:
            _gdi32.SelectObject(hdc, old_font)

        if window_style(hwnd) & _SBARS_SIZEGRIP and not _user32.IsZoomed(_user32.GetParent(hwnd)):
            dot = max(2, round(2 * scale))
            for row in range(3):
                for column in range(3 - row):
                    left = rect.right - (column + 1) * dot * 2
                    top = rect.bottom - (row + 1) * dot * 2
                    square = wintypes.RECT(left, top, left + dot, top + dot)
                    _user32.FillRect(hdc, ctypes.byref(square), self._grip_brush)

    def _paint_tabs(self, hwnd, hdc):
        """The strip in BG, the page frame in EDGE, the tabs behind in TAB
        and the selected one in BG, open into the page it shows."""
        rect = wintypes.RECT()
        _user32.GetClientRect(hwnd, ctypes.byref(rect))
        _user32.FillRect(hdc, ctypes.byref(rect), self._brush)
        page = wintypes.RECT(rect.left, rect.top, rect.right, rect.bottom)
        _user32.SendMessageW(hwnd, _TCM_ADJUSTRECT, 0, ctypes.addressof(page))
        frame = wintypes.RECT(rect.left, page.top - 2, rect.right, rect.bottom)
        _user32.FrameRect(hdc, ctypes.byref(frame), self._edge_brush)

        font = _user32.SendMessageW(hwnd, _WM_GETFONT, 0, 0)
        old_font = _gdi32.SelectObject(hdc, font) if font else None
        _gdi32.SetBkMode(hdc, _TRANSPARENT)
        _gdi32.SetTextColor(hdc, _colorref(TEXT))
        ui_state = _user32.SendMessageW(hwnd, _WM_QUERYUISTATE, 0, 0)
        flags = _DT_CENTER | _DT_VCENTER | _DT_SINGLELINE
        if ui_state & _UISF_HIDEACCEL:
            flags |= _DT_HIDEPREFIX
        selected = _user32.SendMessageW(hwnd, _TCM_GETCURSEL, 0, 0)
        buffer = ctypes.create_unicode_buffer(256)
        for index in range(_user32.SendMessageW(hwnd, _TCM_GETITEMCOUNT, 0, 0)):
            tab = wintypes.RECT()
            _user32.SendMessageW(hwnd, _TCM_GETITEMRECT, index, ctypes.addressof(tab))
            if index == selected:
                # Windows draws the selected tab two pixels larger.
                tab = wintypes.RECT(tab.left - 2, tab.top - 2, tab.right + 2, frame.top + 1)
            _user32.FillRect(hdc, ctypes.byref(tab), self._brush if index == selected else self._tab_brush)
            _user32.FrameRect(hdc, ctypes.byref(tab), self._edge_brush)
            if index == selected:
                # Open the tab's foot into the page.
                foot = wintypes.RECT(tab.left + 1, frame.top, tab.right - 1, frame.top + 1)
                _user32.FillRect(hdc, ctypes.byref(foot), self._brush)
            item = _TCITEMW(mask=_TCIF_TEXT, pszText=ctypes.cast(buffer, wintypes.LPWSTR),
                            cchTextMax=len(buffer))
            _user32.SendMessageW(hwnd, _TCM_GETITEMW, index, ctypes.addressof(item))
            _user32.DrawTextW(hdc, buffer.value, -1, ctypes.byref(tab), flags)
            if index == selected and _user32.GetFocus() == hwnd \
                    and not ui_state & _UISF_HIDEFOCUS:
                focus = wintypes.RECT(tab.left + 3, tab.top + 3, tab.right - 3, tab.bottom - 3)
                _user32.DrawFocusRect(hdc, ctypes.byref(focus))
        if old_font:
            _gdi32.SelectObject(hdc, old_font)

    def _paint_edge(self, hwnd):
        """The client edge's outer pixel in EDGE, its inner one in the field
        colour, over the white the theme drew."""
        if not _user32.GetWindowLongW(hwnd, _GWL_EXSTYLE) & _WS_EX_CLIENTEDGE:
            return
        frame = wintypes.RECT()
        _user32.GetWindowRect(hwnd, ctypes.byref(frame))
        edge = wintypes.RECT(0, 0, frame.right - frame.left, frame.bottom - frame.top)
        hdc = _user32.GetWindowDC(hwnd)
        try:
            _user32.FrameRect(hdc, ctypes.byref(edge), self._edge_brush)
            edge = wintypes.RECT(edge.left + 1, edge.top + 1, edge.right - 1, edge.bottom - 1)
            _user32.FrameRect(hdc, ctypes.byref(edge), self._field_brush)
        finally:
            _user32.ReleaseDC(hwnd, hdc)

    def _paint(self, hwnd, hdc):
        rect = wintypes.RECT()
        _user32.GetClientRect(hwnd, ctypes.byref(rect))
        _user32.FillRect(hdc, ctypes.byref(rect), self._brush)

        radio = window_style(hwnd) & BS_TYPEMASK in _RADIO_TYPES
        part = _BP_RADIOBUTTON if radio else _BP_CHECKBOX
        check = _user32.SendMessageW(hwnd, _BM_GETCHECK, 0, 0)
        button_state = _user32.SendMessageW(hwnd, _BM_GETSTATE, 0, 0)
        enabled = bool(_user32.IsWindowEnabled(hwnd))
        if not enabled:
            look = 3
        elif button_state & _BST_PUSHED:
            look = 2
        elif button_state & _BST_HOT:
            look = 1
        else:
            look = 0
        # The theme's states run unchecked, checked, mixed, four looks each:
        # normal, hot, pressed, disabled.
        if check & _BST_INDETERMINATE and not radio:
            group = 8
        elif check & _BST_CHECKED:
            group = 4
        else:
            group = 0
        state = group + look + 1

        theme = self._theme(hwnd)
        box = wintypes.SIZE()
        _uxtheme.GetThemePartSize(theme, hdc, part, state, None, _TS_DRAW, ctypes.byref(box))
        top = rect.top + (rect.bottom - rect.top - box.cy) // 2
        glyph = wintypes.RECT(rect.left, top, rect.left + box.cx, top + box.cy)
        _uxtheme.DrawThemeBackground(theme, hdc, part, state, ctypes.byref(glyph), None)

        length = _user32.GetWindowTextLengthW(hwnd)
        if not length:
            return
        buffer = ctypes.create_unicode_buffer(length + 1)
        _user32.GetWindowTextW(hwnd, buffer, length + 1)
        ui_state = _user32.SendMessageW(hwnd, _WM_QUERYUISTATE, 0, 0)
        flags = _DT_LEFT | _DT_VCENTER | _DT_SINGLELINE
        if ui_state & _UISF_HIDEACCEL:
            flags |= _DT_HIDEPREFIX
        # comctl32's own gap between box and label: a quarter of the box.
        label = wintypes.RECT(glyph.right + max(2, box.cx // 4), rect.top,
                              rect.right, rect.bottom)
        font = _user32.SendMessageW(hwnd, _WM_GETFONT, 0, 0)
        old_font = _gdi32.SelectObject(hdc, font) if font else None
        _gdi32.SetBkMode(hdc, _TRANSPARENT)
        _gdi32.SetTextColor(hdc, _colorref(TEXT if enabled else DISABLED_TEXT))
        _user32.DrawTextW(hdc, buffer.value, -1, ctypes.byref(label), flags)
        if button_state & _BST_FOCUS and not ui_state & _UISF_HIDEFOCUS:
            measured = wintypes.RECT(label.left, label.top, label.right, label.bottom)
            _user32.DrawTextW(hdc, buffer.value, -1, ctypes.byref(measured),
                              flags | _DT_CALCRECT)
            height = measured.bottom - measured.top
            focus_top = rect.top + (rect.bottom - rect.top - height) // 2 - 1
            focus = wintypes.RECT(label.left - 1, focus_top,
                                  min(measured.right + 1, rect.right),
                                  focus_top + height + 2)
            _user32.DrawFocusRect(hdc, ctypes.byref(focus))
        if old_font:
            _gdi32.SelectObject(hdc, old_font)
