"""Apps' icons on the right of the menu bar, the Mac's counterpart of the
Windows tray (`win/selfdrive/tray.py`), read through each app's
AXExtrasMenuBar.

  - THE SYSTEM'S OWN ITEMS ARE LEFT OUT: Control Centre hosts the clock,
    battery and Wi-Fi, and Spotlight its own, and none of them opens an app.
  - AN ITEM WITH NO NAME IS CALLED BY ITS APP'S NAME, as VoiceOver's menu
    extras list does.
  - CLAUDIO'S OWN IS LEFT OUT: Claudio never drives Claudio.
"""

import os

from AppKit import NSWorkspace

from . import ax


_SYSTEM_HOSTS = {"com.apple.controlcenter", "com.apple.Spotlight",
                 "com.apple.systemuiserver"}


class Extra:
    """One menu bar item: what it is called, its element and its app."""

    def __init__(self, label, element, pid):
        self.label = label
        self.element = element
        self.pid = pid


def extras():
    """Every app's menu bar item, left to right as macOS lists apps."""
    own = os.getpid()
    found = []
    for running in NSWorkspace.sharedWorkspace().runningApplications():
        pid = running.processIdentifier()
        if pid == own or running.bundleIdentifier() in _SYSTEM_HOSTS:
            continue
        bar = ax.read(ax.app_element(pid), "AXExtrasMenuBar")
        if bar is None:
            continue
        app_name = str(running.localizedName() or "")
        for element in ax.read(bar, "AXChildren") or ():
            label = ax.name_of(element) or app_name
            if label:
                found.append(Extra(label, element, pid))
    return found


def find(label):
    """The item called `label`, or None."""
    return next((extra for extra in extras() if extra.label == label), None)


def open_menu(extra):
    """The menu an item has open, or None."""
    for child in ax.read(extra.element, "AXChildren") or ():
        if ax.read(child, "AXRole") == "AXMenu":
            return child
    return None


def menu_items(menu):
    """The names of a menu's enabled items, with their elements."""
    items = {}
    for child in ax.read(menu, "AXChildren") or ():
        if (ax.read(child, "AXRole") == "AXMenuItem"
                and ax.read(child, "AXEnabled") is not False):
            name = ax.name_of(child)
            if name:
                items[name] = child
    return items
