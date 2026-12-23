"""Draws Claudio's icon and writes every file made from it. Run on a Mac, with
a Python that has PyObjC, after changing the drawing:

    "$HOME/Applications/Claudio Dev.app/Contents/MacOS/python" ProjectBuilds/make_icons.py

The icon is a speech bubble with sound waves coming from it: Claude, speaking.
It is drawn here in code rather than kept as a picture, so every size is drawn
sharp rather than scaled, and the files below always match one another.

Writes:
  - ProjectAssets/icons/Claudio.icns: the Mac app's icon (`pickup.spec`).
  - ProjectAssets/icons/Claudio.ico: the Windows program's icon, which the
    notification area shows too (`pickup.spec`).
  - Project/mac/icons/menu_bar.png and menu_bar@2x.png: the menu bar item,
    black on transparent, which macOS recolours for the menu bar as a
    template image (`mac/tray_image.py`).

The generated files are committed: Windows builds use them and cannot run
this.
"""

import os
import shutil
import struct
import subprocess
import tempfile

from AppKit import (
    NSBezierPath,
    NSBitmapImageRep,
    NSCalibratedRGBColorSpace,
    NSColor,
    NSCompositingOperationSourceOver,
    NSGradient,
    NSGraphicsContext,
    NSLineCapStyleRound,
    NSPNGFileType,
)
from Foundation import NSMakePoint, NSMakeRect


ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSETS = os.path.join(ROOT, "ProjectAssets", "icons")
MENU_BAR = os.path.join(ROOT, "Project", "mac", "icons")

# The app icon's colours: a warm terracotta, lighter at the top.
TOP = (0.89, 0.50, 0.37)
BOTTOM = (0.76, 0.33, 0.23)


def _glyph(color, scale, dx, dy):
    """The bubble and its waves, drawn in a 100 by 100 box with y upwards
    and centred in it, scaled by `scale` and moved by `dx`, `dy`."""

    def pt(x, y):
        return NSMakePoint(dx + x * scale, dy + y * scale)

    color.set()
    bubble = NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
        NSMakeRect(dx + 6 * scale, dy + 32 * scale, 56 * scale, 46 * scale),
        14 * scale, 14 * scale)
    bubble.fill()
    tail = NSBezierPath.bezierPath()
    tail.moveToPoint_(pt(14, 38))
    tail.lineToPoint_(pt(8, 16))
    tail.lineToPoint_(pt(32, 34))
    tail.closePath()
    tail.fill()
    for radius in (20, 34):
        wave = NSBezierPath.bezierPath()
        wave.appendBezierPathWithArcWithCenter_radius_startAngle_endAngle_(
            pt(56, 55), radius * scale, -48, 48)
        wave.setLineWidth_(7 * scale)
        wave.setLineCapStyle_(NSLineCapStyleRound)
        wave.stroke()


def _render(pixels, draw):
    rep = NSBitmapImageRep.alloc().initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
        None, pixels, pixels, 8, 4, True, False, NSCalibratedRGBColorSpace,
        0, 0)
    context = NSGraphicsContext.graphicsContextWithBitmapImageRep_(rep)
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.setCurrentContext_(context)
    context.setShouldAntialias_(True)
    context.setCompositingOperation_(NSCompositingOperationSourceOver)
    draw(pixels)
    context.flushGraphics()
    NSGraphicsContext.restoreGraphicsState()
    return bytes(rep.representationUsingType_properties_(NSPNGFileType, {}))


def _app_icon(pixels):
    # Apple's grid: the tile is 824 of 1024, inset 100, corner radius 185.
    unit = pixels / 1024
    tile = NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
        NSMakeRect(100 * unit, 100 * unit, 824 * unit, 824 * unit),
        185 * unit, 185 * unit)
    NSGradient.alloc().initWithStartingColor_endingColor_(
        NSColor.colorWithCalibratedRed_green_blue_alpha_(*BOTTOM, 1),
        NSColor.colorWithCalibratedRed_green_blue_alpha_(*TOP, 1),
    ).drawInBezierPath_angle_(tile, 90)
    size = 560 * unit
    _glyph(NSColor.whiteColor(), size / 100, 232 * unit, 222 * unit)


def _menu_bar(pixels):
    # A little inside the square, as macOS's own menu bar icons are.
    _glyph(NSColor.blackColor(), pixels * 0.94 / 100, pixels * 0.03,
           pixels * 0.03)


def _write(path, data):
    with open(path, "wb") as handle:
        handle.write(data)


def _icns():
    folder = tempfile.mkdtemp()
    iconset = os.path.join(folder, "Claudio.iconset")
    os.mkdir(iconset)
    try:
        for points in (16, 32, 128, 256, 512):
            _write(os.path.join(iconset, f"icon_{points}x{points}.png"),
                   _render(points, _app_icon))
            _write(os.path.join(iconset, f"icon_{points}x{points}@2x.png"),
                   _render(points * 2, _app_icon))
        subprocess.run(["iconutil", "-c", "icns", iconset, "-o",
                        os.path.join(ASSETS, "Claudio.icns")], check=True)
    finally:
        shutil.rmtree(folder)


def _ico():
    """A Windows icon holding PNG images, which Windows Vista onwards reads."""
    sizes = (16, 24, 32, 48, 64, 128, 256)
    images = [_render(size, _app_icon) for size in sizes]
    header = struct.pack("<HHH", 0, 1, len(images))
    offset = len(header) + 16 * len(images)
    entries = b""
    for size, data in zip(sizes, images):
        # A width or height of 256 is written as 0.
        side = size % 256
        entries += struct.pack("<BBBBHHII", side, side, 0, 0, 1, 32,
                               len(data), offset)
        offset += len(data)
    _write(os.path.join(ASSETS, "Claudio.ico"),
           header + entries + b"".join(images))


def main():
    os.makedirs(ASSETS, exist_ok=True)
    os.makedirs(MENU_BAR, exist_ok=True)
    _icns()
    _ico()
    # The menu bar is 22 points high; its icons are drawn 18 points square.
    _write(os.path.join(MENU_BAR, "menu_bar.png"), _render(18, _menu_bar))
    _write(os.path.join(MENU_BAR, "menu_bar@2x.png"), _render(36, _menu_bar))
    print("Wrote", ASSETS, "and", MENU_BAR)


if __name__ == "__main__":
    main()
