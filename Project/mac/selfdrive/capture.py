"""A picture of another app's window, for the apps whose accessibility tree
says nothing useful: the Mac counterpart of `win/selfdrive/capture.py`.

  - SCREENCAPTUREKIT TAKES THE WINDOW ON ITS OWN, from its own content, so a
    window behind others or partly off screen is pictured whole and nothing
    in front of it shows. CGWindowListCreateImage is obsolete from macOS 15.
  - THE PICTURE IS IN THE WINDOW'S POINTS, the units click takes, with 0,0
    at the top left of the whole window, title bar included
    (`native._screen_point` measures from there too), scaled down to
    `picture.VISION_LONG_EDGE`.
  - NEEDS SCREEN RECORDING, asked for once at the first picture.

ScreenCaptureKit answers through completion handlers on a queue of its own,
waited for here, so this may be called from any thread.
"""

import threading

import Quartz
import ScreenCaptureKit as SCK
from Foundation import NSMutableData

from applog import log as _log
from selfdrive.picture import (
    SCREEN,
    VISION_LONG_EDGE,
    Shot,
    column_name,
    grid_for,
    scaled_size,
)


class CaptureError(RuntimeError):
    """The window could not be photographed at all."""


# How long ScreenCaptureKit is given to answer.
_ANSWER_WITHIN = 5.0
# How far, in points, a ScreenCaptureKit window's frame may be from the
# accessibility frame of the same window: they agree exactly when measured,
# and this absorbs rounding.
_FRAME_SLACK = 2

# Colours as (red, green, blue): magenta lines on yellow label backs for the
# grid, both rare in app chrome, and cyan for the controls from the tree.
_LINE = (1.0, 0.0, 1.0)
_LABEL_BACK = (1.0, 1.0, 0.0)
_MARK = (0.0, 1.0, 1.0)
_LABEL_TEXT = (0.0, 0.0, 0.0)
_LABEL_POINTS = 11


def _answer(call):
    """Call `call(handler)` and wait for ScreenCaptureKit's answer, returning
    (value, error)."""
    done = threading.Event()
    got = {}

    def handler(value, error):
        got["value"], got["error"] = value, error
        done.set()

    call(handler)
    if not done.wait(_ANSWER_WITHIN):
        raise CaptureError("macOS did not answer the request for a picture.")
    return got["value"], got["error"]


def _allowed():
    """Whether Screen Recording is allowed, asking for it the first time."""
    if Quartz.CGPreflightScreenCaptureAccess():
        return True
    Quartz.CGRequestScreenCaptureAccess()
    return False


def _sc_window(pid, frame, title):
    """ScreenCaptureKit's window for the app `pid`'s window at `frame`."""
    content, error = _answer(lambda handler: SCK.SCShareableContent
                             .getShareableContentExcludingDesktopWindows_onScreenWindowsOnly_completionHandler_(
                                 True, False, handler))
    if content is None:
        raise CaptureError(f"macOS would not list its windows: {error}")
    left, top, width, height = frame
    matches = []
    for window in content.windows():
        app = window.owningApplication()
        if app is None or app.processID() != pid:
            continue
        box = window.frame()
        if (abs(box.origin.x - left) <= _FRAME_SLACK
                and abs(box.origin.y - top) <= _FRAME_SLACK
                and abs(box.size.width - width) <= _FRAME_SLACK
                and abs(box.size.height - height) <= _FRAME_SLACK):
            matches.append(window)
    if len(matches) > 1:
        titled = [w for w in matches if (w.title() or "") == title]
        matches = titled or matches
    if not matches:
        raise CaptureError("The window could not be found to photograph it.")
    return matches[0]


def _take(window, width, height):
    """The window's content as a CGImage `width` by `height` pixels."""
    content_filter = SCK.SCContentFilter.alloc()\
        .initWithDesktopIndependentWindow_(window)
    config = SCK.SCStreamConfiguration.alloc().init()
    config.setWidth_(width)
    config.setHeight_(height)
    config.setShowsCursor_(False)
    config.setScalesToFit_(True)
    image, error = _answer(lambda handler: SCK.SCScreenshotManager
                           .captureImageWithFilter_configuration_completionHandler_(
                               content_filter, config, handler))
    if image is None:
        raise CaptureError(f"macOS would not photograph the window: {error}")
    return image


class _Canvas:
    """A bitmap to draw the picture and its marks on, in top-left
    coordinates like the window's."""

    def __init__(self, image, width, height):
        self.width = width
        self.height = height
        space = Quartz.CGColorSpaceCreateDeviceRGB()
        self.context = Quartz.CGBitmapContextCreate(
            None, width, height, 8, 0, space,
            Quartz.kCGImageAlphaPremultipliedLast)
        if self.context is None:
            raise CaptureError("macOS would not make a picture that size.")
        Quartz.CGContextDrawImage(self.context,
                                  Quartz.CGRectMake(0, 0, width, height),
                                  image)

    def _y(self, y):
        return self.height - y

    def line(self, start, end, colour, width):
        context = self.context
        Quartz.CGContextSetRGBStrokeColor(context, *colour, 1.0)
        Quartz.CGContextSetLineWidth(context, width)
        Quartz.CGContextMoveToPoint(context, start[0], self._y(start[1]))
        Quartz.CGContextAddLineToPoint(context, end[0], self._y(end[1]))
        Quartz.CGContextStrokePath(context)

    def box(self, left, top, right, bottom, colour, width):
        Quartz.CGContextSetRGBStrokeColor(self.context, *colour, 1.0)
        Quartz.CGContextSetLineWidth(self.context, width)
        Quartz.CGContextStrokeRect(self.context, Quartz.CGRectMake(
            left, self._y(bottom), right - left, bottom - top))

    def label(self, x, y, text, back):
        """`text` on a filled back, its top left at (x, y)."""
        from AppKit import NSFont
        from CoreText import (
            CTLineCreateWithAttributedString,
            CTLineDraw,
            CTLineGetTypographicBounds,
            kCTFontAttributeName,
            kCTForegroundColorFromContextAttributeName,
        )
        from Foundation import NSAttributedString

        font = NSFont.boldSystemFontOfSize_(_LABEL_POINTS)
        line = CTLineCreateWithAttributedString(
            NSAttributedString.alloc().initWithString_attributes_(
                text, {kCTFontAttributeName: font,
                       kCTForegroundColorFromContextAttributeName: True}))
        width, ascent, descent, _ = CTLineGetTypographicBounds(
            line, None, None, None)
        height = ascent + descent
        context = self.context
        Quartz.CGContextSetRGBFillColor(context, *back, 1.0)
        Quartz.CGContextFillRect(context, Quartz.CGRectMake(
            x, self._y(y + height + 1), width + 2, height + 1))
        Quartz.CGContextSetRGBFillColor(context, *_LABEL_TEXT, 1.0)
        Quartz.CGContextSetTextPosition(context, x + 1,
                                        self._y(y + ascent))
        CTLineDraw(line, context)

    def png(self):
        image = Quartz.CGBitmapContextCreateImage(self.context)
        data = NSMutableData.data()
        destination = Quartz.CGImageDestinationCreateWithData(
            data, "public.png", 1, None)
        Quartz.CGImageDestinationAddImage(destination, image, None)
        if not Quartz.CGImageDestinationFinalize(destination):
            raise CaptureError("The picture could not be made into a PNG.")
        return bytes(data)


def _overlay(canvas, grid, scale):
    for column in range(1, grid.columns):
        x = int(column * grid.spacing * scale)
        canvas.line((x, 0), (x, canvas.height), _LINE, 1)
    for row in range(1, grid.rows):
        y = int(row * grid.spacing * scale)
        canvas.line((0, y), (canvas.width, y), _LINE, 1)
    for column in range(grid.columns):
        for row in range(grid.rows):
            canvas.label(int(column * grid.spacing * scale) + 2,
                         int(row * grid.spacing * scale) + 1,
                         f"{column_name(column)}{row + 1}", _LABEL_BACK)


def _outline(canvas, marks, scale):
    """Each control outlined and numbered inside its top left corner, so a
    label at the window's edge is not cut off."""
    for number, (left, top, right, bottom) in marks:
        canvas.box(left * scale, top * scale, right * scale, bottom * scale,
                   _MARK, 2)
        canvas.label(int(left * scale) + 2, int(top * scale) + 2,
                     str(number), _MARK)


def pixels(pid, frame, title):
    """The app `pid`'s window at `frame` at one pixel a point, as (width,
    height, bytes of BGRA top down) like Windows' `capture.pixels`, for
    finding a spot again (`selfdrive.relocate`), or None. Never asks for
    Screen Recording: it runs as a question opens, not at the user's
    request."""
    try:
        if not Quartz.CGPreflightScreenCaptureAccess():
            return None
        width, height = int(round(frame[2])), int(round(frame[3]))
        if width <= 0 or height <= 0:
            return None
        image = _take(_sc_window(pid, frame, title), width, height)
        context = Quartz.CGBitmapContextCreate(
            None, width, height, 8, width * 4,
            Quartz.CGColorSpaceCreateDeviceRGB(),
            Quartz.kCGImageAlphaPremultipliedFirst
            | Quartz.kCGBitmapByteOrder32Little)
        Quartz.CGContextDrawImage(context, Quartz.CGRectMake(0, 0, width,
                                                             height), image)
        drawn = Quartz.CGBitmapContextCreateImage(context)
        data = Quartz.CGDataProviderCopyData(
            Quartz.CGImageGetDataProvider(drawn))
        return width, height, bytes(data)
    except Exception as exc:
        _log(f"pixels: {type(exc).__name__}: {exc}")
        return None


def grab(pid, frame, title, long_edge=VISION_LONG_EDGE, grid=True, marks=(),
         renumbered=False, cut=False):
    """A picture of the app `pid`'s window at `frame` (x, y, width, height
    in screen points), ready to be looked at. `marks` is (number, box) per
    control to outline, the box in window points, and `cut` whether the
    window has more than were looked at, for the legend."""
    if not _allowed():
        raise CaptureError(
            "macOS has not allowed Claudio to take pictures of windows. "
            "Allow it under Screen and System Audio Recording in Privacy and "
            "Security settings, then try again.")
    width, height = int(round(frame[2])), int(round(frame[3]))
    if width <= 0 or height <= 0:
        raise CaptureError("The window has no size to photograph.")
    out_width, out_height, scale = scaled_size(width, height, long_edge)
    window = _sc_window(pid, frame, title)
    canvas = _Canvas(_take(window, out_width, out_height), out_width,
                     out_height)
    ruler = grid_for(width, height)
    if grid:
        _overlay(canvas, ruler, scale)
    if marks:
        _outline(canvas, marks, scale)
    png = canvas.png()
    _log(f"capture: {width}x{height} points as {out_width}x{out_height}, "
         f"{len(png)} bytes, {len(marks)} outlined")
    return Shot(png, width, height, scale, ruler, SCREEN, marked=len(marks),
                title=title, renumbered=renumbered, cut=cut)
