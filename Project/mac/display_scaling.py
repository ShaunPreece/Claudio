"""macOS's display scaling (`display_scaling`): Cocoa draws every window at
the display's backing scale by itself, so there is nothing to declare."""


def declare():
    return "native"
