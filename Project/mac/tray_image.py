"""macOS's menu bar picture (`tray_image`): a template image, black on
transparent, which macOS draws in the menu bar's own colour, light or dark.

wx gives the status item whatever bitmap it is handed and never marks it a
template, and it offers no handle to the item. The item's button is reached
through the status bar window AppKit makes for it in this process, which
holds Claudio's item and no other.
"""

import os

from applog import log


_FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icons")
# Points: the menu bar is 22 high, and its icons are drawn 18 square.
_SIZE = 18

_image = None


def _template():
    global _image
    if _image is None:
        from AppKit import NSImage, NSImageRep
        from Foundation import NSMakeSize

        image = NSImage.alloc().initWithSize_(NSMakeSize(_SIZE, _SIZE))
        for name in ("menu_bar.png", "menu_bar@2x.png"):
            reps = NSImageRep.imageRepsWithContentsOfFile_(
                os.path.join(_FOLDER, name))
            for rep in reps or ():
                rep.setSize_(NSMakeSize(_SIZE, _SIZE))
                image.addRepresentation_(rep)
        if not image.representations():
            raise OSError(f"no menu bar picture in {_FOLDER}")
        image.setTemplate_(True)
        _image = image
    return _image


def _buttons(view):
    if view.className() == "NSStatusBarButton":
        yield view
    for child in view.subviews():
        yield from _buttons(child)


def dress(_icon):
    try:
        from AppKit import NSApp

        image = _template()
        found = False
        for window in NSApp().windows():
            if window.className() == "NSStatusBarWindow":
                for button in _buttons(window.contentView()):
                    button.setImage_(image)
                    found = True
        if not found:
            log("tray: no menu bar item found to give its picture")
    except Exception as exc:  # noqa: BLE001 - the item keeps wx's picture
        log(f"tray: menu bar picture not set: {exc!r}")
