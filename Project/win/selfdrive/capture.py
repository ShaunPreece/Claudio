"""Seeing the target as pixels, for the apps whose tree says nothing useful.

The `uia` control list stays the first choice, but a whole class of app reports
nothing useful: a JUCE window reports fourteen elements for a screen of
controls, two named, and every bounding rectangle 0,0,0,0. For those, pixels
supply where things are as well as what they are.

  - A CAPTURE CAN SUCCEED AND BE WRONG. See `_order`.
  - THE COORDINATE SPACE IS THE CLIENT AREA, not the window, so the frame puts
    no offset between the picture and a click.
  - THE GRID IS A RULER, so a coordinate read off a picture can be checked.
  - THE LABELS ARE IN WINDOW PIXELS, so a downscaled picture needs no
    arithmetic from whoever reads it. Moving them to image pixels would mean
    scaling every coordinate the model returns.

DPI awareness is set once per process by `main.py` before wx starts. Without it
the capture is of the wrong region, so it is checked and logged here.

Capture, scaling and drawing are GDI called through ctypes, and PNG encoding is
stdlib zlib, never Pillow, so the installer and its third-party notices do not
grow. NEVER pywin32's `win32ui`: it wraps MFC and loads mfc140u.dll, which
comes with the Visual C++ Redistributable rather than Windows. PyInstaller
does not bundle it because it sits in System32, so on a PC without the x64
redistributable (a fresh install, or ARM64 running the app emulated) the import
fails and the app cannot start (tests/test_no_mfc.py).
"""

import ctypes
import math
import struct
import zlib
from contextlib import contextmanager
from ctypes import wintypes

import win32con
import win32gui

from applog import log as _log
from selfdrive.picture import PRINTWINDOW, SCREEN, VISION_LONG_EDGE, Grid, Shot  # noqa: F401
from selfdrive.picture import column_name as _column_name
from selfdrive.picture import grid_for as _grid_for
from selfdrive.picture import scaled_size as _scaled_size

from .windows import in_front


_user32 = ctypes.WinDLL("user32", use_last_error=True)
_gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)


def _bind(dll, name, restype, *argtypes):
    """A GDI or user32 function with its signature declared. Without it ctypes
    passes and returns 32-bit ints, which truncates 64-bit handles."""
    function = getattr(dll, name)
    function.restype = restype
    function.argtypes = argtypes
    return function


_HDC = wintypes.HDC
_HGDIOBJ = wintypes.HGDIOBJ
_INT = ctypes.c_int
_COLORREF = wintypes.DWORD

_GetDC = _bind(_user32, "GetDC", _HDC, wintypes.HWND)
_ReleaseDC = _bind(_user32, "ReleaseDC", _INT, wintypes.HWND, _HDC)
_PrintWindow = _bind(_user32, "PrintWindow", wintypes.BOOL,
                     wintypes.HWND, _HDC, wintypes.UINT)
_CreateCompatibleDC = _bind(_gdi32, "CreateCompatibleDC", _HDC, _HDC)
_CreateCompatibleBitmap = _bind(_gdi32, "CreateCompatibleBitmap",
                                wintypes.HBITMAP, _HDC, _INT, _INT)
_SelectObject = _bind(_gdi32, "SelectObject", _HGDIOBJ, _HDC, _HGDIOBJ)
_DeleteObject = _bind(_gdi32, "DeleteObject", wintypes.BOOL, _HGDIOBJ)
_DeleteDC = _bind(_gdi32, "DeleteDC", wintypes.BOOL, _HDC)
_GetDIBits = _bind(_gdi32, "GetDIBits", _INT, _HDC, wintypes.HBITMAP,
                   wintypes.UINT, wintypes.UINT, ctypes.c_void_p,
                   ctypes.c_void_p, wintypes.UINT)
_SetStretchBltMode = _bind(_gdi32, "SetStretchBltMode", _INT, _HDC, _INT)
_SetBrushOrgEx = _bind(_gdi32, "SetBrushOrgEx", wintypes.BOOL,
                       _HDC, _INT, _INT, ctypes.c_void_p)
_StretchBlt = _bind(_gdi32, "StretchBlt", wintypes.BOOL,
                    _HDC, _INT, _INT, _INT, _INT,
                    _HDC, _INT, _INT, _INT, _INT, wintypes.DWORD)
_CreatePen = _bind(_gdi32, "CreatePen", _HGDIOBJ, _INT, _INT, _COLORREF)
_CreateFontW = _bind(_gdi32, "CreateFontW", _HGDIOBJ,
                     _INT, _INT, _INT, _INT, _INT,
                     wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                     wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                     wintypes.DWORD, wintypes.DWORD, wintypes.LPCWSTR)
_SetBkMode = _bind(_gdi32, "SetBkMode", _INT, _HDC, _INT)
_SetBkColor = _bind(_gdi32, "SetBkColor", _COLORREF, _HDC, _COLORREF)
_SetTextColor = _bind(_gdi32, "SetTextColor", _COLORREF, _HDC, _COLORREF)
_MoveToEx = _bind(_gdi32, "MoveToEx", wintypes.BOOL,
                  _HDC, _INT, _INT, ctypes.c_void_p)
_LineTo = _bind(_gdi32, "LineTo", wintypes.BOOL, _HDC, _INT, _INT)
_TextOutW = _bind(_gdi32, "TextOutW", wintypes.BOOL,
                  _HDC, _INT, _INT, wintypes.LPCWSTR, _INT)

# PW_RENDERFULLCONTENT: without it anything drawn through DirectComposition
# (XAML, Chromium, WebView2) captures as an empty frame.
_PW_RENDERFULLCONTENT = 0x00000002

# The small picture used as click evidence. See `moved`.
_FINGERPRINT_EDGE = 320

# How far a fingerprint pixel's colour must move, on any channel out of 255,
# to count as changed. Absorbs HALFTONE rounding between two readings.
_PIXEL_TOLERANCE = 16

# The smallest change `moved` reports, as an area of WINDOW pixels, so it means
# the same at every window size. NEVER COMPARE FOR EQUALITY: a blinking caret
# makes two readings of an idle window differ in about five runs of twelve,
# which makes "the screen changed" meaningless and ends the settle wait at
# once.
# Measured at a 1915 pixel wide window: a caret reads as about 140, a closing
# dropdown about 12000. A threshold of 1% of the window (about 21000 there)
# misses the dropdown. A checkbox tick on its own (about 290) is below this
# and goes unnoticed, which costs only the wording: a click never claims
# success either way.
_NOTICEABLE = 600

# The spot around a click, read at full resolution so that a checkbox tick is a
# large part of what is compared rather than a few pixels of a shrunk window.
# The pointer's hover state is drawn before the first reading, so almost any
# change there is the click's doing.
_SPOT_RADIUS = 40
_SPOT_NOTICEABLE = 12

# COLORREF is 0x00BBGGRR. Magenta lines and yellow label backs, both rare in
# application chrome.
_LINE_COLOUR = 0x00FF00FF
_LABEL_BACK = 0x0000FFFF
_LABEL_TEXT = 0x00000000
# Controls from the tree, outlined in cyan so they cannot be mistaken for the
# grid.
_MARK_COLOUR = 0x00FFFF00

_SRCCOPY = 0x00CC0020
_HALFTONE = 4
_DIB_RGB_COLORS = 0
_DEFAULT_CHARSET = 1
_LABEL_FONT = "Segoe UI"
_LABEL_HEIGHT = 13

class CaptureError(RuntimeError):
    """The window could not be photographed at all."""


class _BitmapInfoHeader(ctypes.Structure):
    _fields_ = [
        ("biSize", wintypes.DWORD),
        ("biWidth", ctypes.c_long),
        ("biHeight", ctypes.c_long),
        ("biPlanes", wintypes.WORD),
        ("biBitCount", wintypes.WORD),
        ("biCompression", wintypes.DWORD),
        ("biSizeImage", wintypes.DWORD),
        ("biXPelsPerMeter", ctypes.c_long),
        ("biYPelsPerMeter", ctypes.c_long),
        ("biClrUsed", wintypes.DWORD),
        ("biClrImportant", wintypes.DWORD),
    ]


def _dpi_aware():
    """Whether this process reads real pixels. Logged, never fixed here.

    Answers True when it cannot tell, so only a reading that says otherwise
    is logged as unaware."""
    try:
        # 0 = PROCESS_DPI_UNAWARE.
        awareness = ctypes.c_int()
        if ctypes.windll.shcore.GetProcessDpiAwareness(
                None, ctypes.byref(awareness)) == 0:
            return awareness.value != 0
    except (OSError, AttributeError) as exc:
        _log(f"capture: DPI awareness unreadable: {exc}")
    return True


class _Canvas:
    """A GDI bitmap that can be blitted into, drawn on and read out. Owns
    handles Windows will not collect, so every path closes it.
    """

    def __init__(self, width, height):
        self.width = width
        self.height = height
        self.dc = None
        screen = _GetDC(None)
        if not screen:
            raise CaptureError("Windows would not lend a screen to copy from.")
        dc = bitmap = None
        try:
            dc = _CreateCompatibleDC(screen)
            # Compatible with the SCREEN, not the new DC: a fresh memory DC
            # holds a 1 by 1 monochrome bitmap, and a bitmap made to match it
            # is monochrome too.
            if dc:
                bitmap = _CreateCompatibleBitmap(screen, width, height)
        finally:
            _ReleaseDC(None, screen)
        if not bitmap:
            if dc:
                _DeleteDC(dc)
            raise CaptureError("Windows would not make a picture that size.")
        self.dc = dc
        self._bitmap = bitmap
        self._previous = _SelectObject(dc, bitmap)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def close(self):
        if self.dc is None:
            return
        try:
            _SelectObject(self.dc, self._previous)
            _DeleteObject(self._bitmap)
            _DeleteDC(self.dc)
        finally:
            self.dc = None

    def bits(self):
        """The pixels, top down, four bytes each, as BGRX.

        `GetDIBits` rather than `GetBitmapBits`: a device bitmap is in the
        display's own format, which is not 32 bit over RDP, and the negative
        height pins the row order. Both fail silently, as an upside-down or
        mis-coloured picture.

        The bitmap has to be OUT of the DC for this call.
        """
        header = _BitmapInfoHeader()
        header.biSize = ctypes.sizeof(_BitmapInfoHeader)
        header.biWidth = self.width
        header.biHeight = -self.height
        header.biPlanes = 1
        header.biBitCount = 32
        header.biCompression = 0
        buffer = ctypes.create_string_buffer(self.width * self.height * 4)
        _SelectObject(self.dc, self._previous)
        try:
            copied = _GetDIBits(
                self.dc, self._bitmap, 0, self.height,
                buffer, ctypes.byref(header), _DIB_RGB_COLORS,
            )
        finally:
            _SelectObject(self.dc, self._bitmap)
        if copied != self.height:
            raise CaptureError("Windows would not hand over the pixels.")
        return buffer.raw


def _client_box(hwnd):
    """The client area: its size, and where it sits inside the window rect."""
    left, top, right, bottom = win32gui.GetClientRect(hwnd)
    width, height = right - left, bottom - top
    if width <= 0 or height <= 0:
        raise CaptureError("The window has nothing in it to photograph.")
    origin_x, origin_y = win32gui.ClientToScreen(hwnd, (0, 0))
    window = win32gui.GetWindowRect(hwnd)
    return width, height, origin_x, origin_y, window


def _draw(hwnd, source, out_width, out_height, region=None):
    """Photograph the client area, or a (left, top, width, height) region of
    it, into a canvas of the requested size.

    Scaled by `StretchBlt` here, so the grid is drawn at the final resolution
    and stays sharp.
    """
    client_width, client_height, origin_x, origin_y, window = _client_box(hwnd)
    left, top, width, height = region or (0, 0, client_width, client_height)
    origin_x += left
    origin_y += top
    canvas = _Canvas(out_width, out_height)
    try:
        # HALFTONE averages the pixels it drops; the default turns one-pixel
        # text strokes into gaps. The API requires the brush origin to be set
        # after it.
        _SetStretchBltMode(canvas.dc, _HALFTONE)
        _SetBrushOrgEx(canvas.dc, 0, 0, None)
        if source == PRINTWINDOW:
            with _Canvas(window[2] - window[0], window[3] - window[1]) as full:
                if not _PrintWindow(hwnd, full.dc, _PW_RENDERFULLCONTENT):
                    raise CaptureError("Windows refused to draw the window.")
                _stretch(canvas, full.dc,
                         origin_x - window[0], origin_y - window[1],
                         width, height)
        else:
            screen = _GetDC(None)
            if not screen:
                raise CaptureError("Windows would not lend the screen.")
            try:
                _stretch(canvas, screen, origin_x, origin_y, width, height)
            finally:
                _ReleaseDC(None, screen)
        return canvas
    except Exception:
        canvas.close()
        raise


def _stretch(canvas, source_dc, left, top, width, height):
    """Copy a region of `source_dc` onto the whole canvas, scaling to fit."""
    if not _StretchBlt(canvas.dc, 0, 0, canvas.width, canvas.height,
                       source_dc, left, top, width, height, _SRCCOPY):
        raise CaptureError("Windows would not copy the picture.")


def _order(hwnd):
    """Which way to photograph this window, best first.

    THE SCREEN IS PREFERRED WHENEVER THE WINDOW IS IN FRONT. `PrintWindow`
    asks the window to redraw itself, and one that composites through the GPU
    answers with only part of itself: for a JUCE canvas such as the
    RODECaster app, it returns the background and silently leaves out a MODAL
    DIALOG on top, and the picture is not blank, so nothing catches it. It can
    also return all black and report success. `PrintWindow` keeps the window
    that is NOT in front, where the screen would show whatever covers it.

    ONE OF ITS OWN DIALOGS IN FRONT COUNTS AS IN FRONT. The dialog is a window
    of its own, so `PrintWindow` of the target never contains it, and the
    picture would show the window without the dialog the user is answering.
    """
    try:
        if in_front(hwnd):
            return (SCREEN, PRINTWINDOW)
    except win32gui.error as exc:
        # PrintWindow first when unsure: it shows this window whatever covers
        # it, while the screen may show another app entirely.
        _log(f"capture: could not tell whether {hwnd} is in front: {exc}")
    return (PRINTWINDOW, SCREEN)


def _blank(bits):
    """Is every pixel the same colour?

    A prime stride across the whole picture: a real window often has a uniform
    block at the top left.
    """
    if len(bits) < 8:
        return True
    first = bits[0:3]
    for offset in range(0, len(bits) - 4, 997 * 4):
        if bits[offset:offset + 3] != first:
            return False
    return True


@contextmanager
def _ink(canvas, pen_width, pen_colour, weight, label_back):
    """Select a pen and a label font into the canvas, and yield its DC. Both
    are deleted on the way out, after being selected away: GDI will not delete
    an object a DC still holds."""
    pen = _CreatePen(win32con.PS_SOLID, pen_width, pen_colour)
    font = _CreateFontW(_LABEL_HEIGHT, 0, 0, 0, weight, 0, 0, 0,
                        _DEFAULT_CHARSET, 0, 0, 0, 0, _LABEL_FONT)
    if not pen or not font:
        for made in (pen, font):
            if made:
                _DeleteObject(made)
        raise CaptureError("Windows would not make the pen or font to draw with.")
    dc = canvas.dc
    old_pen = _SelectObject(dc, pen)
    old_font = _SelectObject(dc, font)
    _SetBkMode(dc, win32con.OPAQUE)
    _SetBkColor(dc, label_back)
    _SetTextColor(dc, _LABEL_TEXT)
    try:
        yield dc
    finally:
        _SelectObject(dc, old_font)
        _SelectObject(dc, old_pen)
        _DeleteObject(font)
        _DeleteObject(pen)


def _line(dc, start, end):
    _MoveToEx(dc, start[0], start[1], None)
    _LineTo(dc, end[0], end[1])


def _label(dc, x, y, text):
    _TextOutW(dc, x, y, text, len(text))


def _overlay(canvas, grid, scale):
    """Draw the ruler onto the picture."""
    with _ink(canvas, 1, _LINE_COLOUR, 600, _LABEL_BACK) as dc:
        for column in range(1, grid.columns):
            x = int(column * grid.spacing * scale)
            _line(dc, (x, 0), (x, canvas.height))
        for row in range(1, grid.rows):
            y = int(row * grid.spacing * scale)
            _line(dc, (0, y), (canvas.width, y))
        for column in range(grid.columns):
            for row in range(grid.rows):
                _label(dc,
                       int(column * grid.spacing * scale) + 2,
                       int(row * grid.spacing * scale) + 1,
                       f"{_column_name(column)}{row + 1}")


def _outline(canvas, marks, scale):
    """Outline each control and label it with its number, inside its top left
    corner so a label at the window's edge is not cut off."""
    with _ink(canvas, 2, _MARK_COLOUR, 700, _MARK_COLOUR) as dc:
        for number, (left, top, right, bottom) in marks:
            box = (int(left * scale), int(top * scale),
                   int(right * scale), int(bottom * scale))
            # Lines rather than Rectangle, which fills with the brush.
            _MoveToEx(dc, box[0], box[1], None)
            for corner in ((box[2], box[1]), (box[2], box[3]),
                           (box[0], box[3]), (box[0], box[1])):
                _LineTo(dc, *corner)
            _label(dc, box[0] + 2, box[1] + 2, str(number))


def _png(width, height, bits):
    """Encode BGRX pixels as a PNG, with no image library in the way.

    Strided slice assignment swaps the channels about a hundred times faster
    than a loop. Alpha is dropped: `PrintWindow` often leaves it zero.
    """
    pixels = bytearray(width * height * 3)
    pixels[0::3] = bits[2::4]
    pixels[1::3] = bits[1::4]
    pixels[2::3] = bits[0::4]
    stride = width * 3
    view = memoryview(pixels)
    raw = bytearray()
    for y in range(height):
        raw.append(0)  # Filter type 0: no filtering on this row.
        raw += view[y * stride:(y + 1) * stride]

    def chunk(tag, body):
        return (struct.pack(">I", len(body)) + tag + body
                + struct.pack(">I", zlib.crc32(tag + body) & 0xFFFFFFFF))

    return (b"\x89PNG\r\n\x1a\n"
            + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes(raw), 6))
            + chunk(b"IEND", b""))


def grab(hwnd, long_edge=VISION_LONG_EDGE, grid=True, marks=(), hidden=0,
         renumbered=False, cut=False):
    """A picture of a window's client area, ready to be looked at. `marks` is
    (number, box) per control to outline, the box in client coordinates.
    `hidden` is how many were left out as covered, and `cut` whether the
    window has more than were looked at, for the legend."""
    if not win32gui.IsWindow(hwnd):
        raise CaptureError("That window has closed.")
    if not _dpi_aware():
        _log("capture: this process is NOT DPI aware, so coordinates will be "
             "virtualised and will not match the screen")
    width, height, *_ = _client_box(hwnd)
    out_width, out_height, scale = _scaled_size(width, height, long_edge)
    ruler = _grid_for(width, height)
    last_error = None
    for source in _order(hwnd):
        try:
            canvas = _draw(hwnd, source, out_width, out_height)
        except CaptureError as exc:
            last_error = exc
            continue
        try:
            bits = canvas.bits()
            if _blank(bits) and source == PRINTWINDOW:
                _log("capture: PrintWindow returned a blank image, falling "
                     "back to the screen")
                continue
            if _blank(bits) and source == SCREEN:
                _log("capture: the screen read blank, falling back to "
                     "PrintWindow")
                continue
            if grid:
                _overlay(canvas, ruler, scale)
            if marks:
                _outline(canvas, marks, scale)
            if grid or marks:
                bits = canvas.bits()
            return Shot(_png(out_width, out_height, bits), width, height,
                        scale, ruler, source, marked=len(marks),
                        hidden=hidden, title=win32gui.GetWindowText(hwnd),
                        renumbered=renumbered, cut=cut)
        finally:
            canvas.close()
    raise CaptureError(
        str(last_error) if last_error else
        "The window photographed as a blank image both ways, so there is "
        "nothing to look at."
    )


class Fingerprint:
    """A reading of a window or part of it, how much window each pixel stands
    for, and how big a change in it is worth reporting."""

    def __init__(self, bits, width, scale, noticeable=_NOTICEABLE):
        self.bits = bits
        self.width = width
        # Window pixels per fingerprint pixel, which turns a count of changed
        # pixels into an area that means the same at any window size.
        self.pixel_area = 1 / (scale * scale)
        self.noticeable = noticeable


def moved(before, after):
    """Have two readings changed by more than the screen's own idle noise?

    That is, did more than the reading's `noticeable` area change? For a whole
    window that is anything bigger than a caret, so an option chosen, a
    dropdown closing and a dialog opening all count.

    Every pixel is compared, not a sample: a sample skips most of a small
    change. Identical rows are skipped as whole byte strings, so an idle
    screen costs almost nothing. Unreadable either side answers None, not
    False: "it did not change" and "I could not look" are different answers.
    """
    if (before is None or after is None
            or len(before.bits) != len(after.bits) or not before.width):
        return None
    needed = max(1, math.ceil(before.noticeable / before.pixel_area))
    a, b = before.bits, after.bits
    stride = before.width * 4
    changed = 0
    for row in range(0, len(a), stride):
        if a[row:row + stride] == b[row:row + stride]:
            continue
        for pixel in range(row, row + stride, 4):
            if (abs(a[pixel] - b[pixel]) > _PIXEL_TOLERANCE
                    or abs(a[pixel + 1] - b[pixel + 1]) > _PIXEL_TOLERANCE
                    or abs(a[pixel + 2] - b[pixel + 2]) > _PIXEL_TOLERANCE):
                changed += 1
                if changed >= needed:
                    return True
    return False


def fingerprint(hwnd):
    """A small reading of the window, for comparing with `moved`. Small
    because it runs repeatedly while the screen settles. None rather than an
    exception: failing to check is not failing to act.
    """
    try:
        width, height, *_ = _client_box(hwnd)
        out_width, out_height, scale = _scaled_size(
            width, height, _FINGERPRINT_EDGE)
        # The same source grab() would choose, or the click that opens a
        # dialog reports that nothing happened.
        canvas = _draw(hwnd, _order(hwnd)[0], out_width, out_height)
        try:
            bits = canvas.bits()
        finally:
            canvas.close()
        if _blank(bits):
            return None
        return Fingerprint(bits, out_width, scale)
    except Exception as exc:
        _log(f"fingerprint: {type(exc).__name__}: {exc}")
        return None


def pixels(hwnd):
    """The client area at full size, as (width, height, bytes of BGRX top
    down), for finding a spot again (`selfdrive.relocate`), or None."""
    try:
        width, height, *_ = _client_box(hwnd)
        canvas = _draw(hwnd, _order(hwnd)[0], width, height)
        try:
            bits = canvas.bits()
        finally:
            canvas.close()
        return width, height, bits
    except Exception as exc:
        _log(f"pixels: {type(exc).__name__}: {exc}")
        return None


def spot(hwnd, x, y):
    """The area around a client point at full resolution, for comparing with
    `moved`. Not blank-tested, unlike `fingerprint`: the empty space a click
    can land on is legitimately one colour.
    """
    try:
        width, height, *_ = _client_box(hwnd)
        left, top = max(0, x - _SPOT_RADIUS), max(0, y - _SPOT_RADIUS)
        right = min(width, x + _SPOT_RADIUS)
        bottom = min(height, y + _SPOT_RADIUS)
        if right <= left or bottom <= top:
            return None
        size = (right - left, bottom - top)
        canvas = _draw(hwnd, _order(hwnd)[0], *size, region=(left, top, *size))
        try:
            bits = canvas.bits()
        finally:
            canvas.close()
        return Fingerprint(bits, size[0], 1.0, noticeable=_SPOT_NOTICEABLE)
    except Exception as exc:
        _log(f"spot: {type(exc).__name__}: {exc}")
        return None
