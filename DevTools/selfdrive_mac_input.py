"""Self Drive's posted input on a Mac, without a drive: keys, typing,
pasting, a click, a scroll and a drag in a TextEdit note, printing each
ActionResult, with the presence watcher running to show the drive's own
input never pauses it.

--stamp checks only that a posted event reaches an event tap still carrying
`keyboard.STAMP`, which presence relies on, by posting a mouse move to where
the pointer already is.

IT TAKES THE FRONT AND POSTS KEYS, so ask before running it, and keep hands
off the keyboard and mouse while it runs: a real key reads as the user
coming back. The app that was in front is brought back at the end, the
user's clipboard is put back, and the note is closed without saving, and
TextEdit quit if this started it, through the accessibility API: an
AppleScript would ask for the Automation permission.

Needs Accessibility and Input Monitoring for the process that runs it.

Run: .venv/bin/python DevTools/selfdrive_mac_input.py [--stamp]
"""

import os
import sys
import tempfile
import time

import Quartz
from AppKit import (
    NSPasteboard,
    NSPasteboardTypeString,
    NSRunningApplication,
    NSWorkspace,
)
from Foundation import NSDate, NSRunLoop


sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "Project"))
from mac.selfdrive import ax, keyboard
from mac.selfdrive.native import NativeChannel
from mac.selfdrive.presence import Watcher


_LINES = 120


def _stamp():
    seen = []

    def heard(_proxy, _kind, event, _refcon):
        seen.append(Quartz.CGEventGetIntegerValueField(
            event, Quartz.kCGEventSourceUserData))
        return event

    tap = Quartz.CGEventTapCreate(
        Quartz.kCGSessionEventTap, Quartz.kCGHeadInsertEventTap,
        Quartz.kCGEventTapOptionListenOnly,
        Quartz.CGEventMaskBit(Quartz.kCGEventMouseMoved), heard, None)
    if tap is None:
        raise SystemExit("No event tap: allow Input Monitoring.")
    source = Quartz.CFMachPortCreateRunLoopSource(None, tap, 0)
    Quartz.CFRunLoopAddSource(Quartz.CFRunLoopGetCurrent(), source,
                              Quartz.kCFRunLoopCommonModes)
    Quartz.CGEventTapEnable(tap, True)
    keyboard.move_to(Quartz.CGEventGetLocation(Quartz.CGEventCreate(None)))
    NSRunLoop.currentRunLoop().runUntilDate_(
        NSDate.dateWithTimeIntervalSinceNow_(0.3))
    print("stamp survives:", keyboard.STAMP in seen, seen)


def _say(what, result):
    print(f"{what}: landed {result.landed}, {result.evidence}: "
          f"{result.detail}")


def _text(channel, target, field):
    return ax.value_text(ax.element_at(
        channel._window(target).element, channel._window(target).app, field))


def _press(element, *names):
    """Press the first descendant button or menu item called one of
    `names`, returning whether one was found."""
    for found in ax._walk_all(element, limit=3000):
        if ax.read(found, "AXRole") in ("AXButton", "AXMenuItem") and \
                ax.name_of(found) in names:
            ax.ax.AXUIElementPerformAction(found, "AXPress")
            return True
    return False


def close_without_saving(pid, title, quit_app):
    """Close TextEdit's window `title` without saving, and quit TextEdit
    when `quit_app`."""
    app = ax.app_element(pid)
    for window in ax.read(app, "AXWindows") or ():
        if ax.name_of(window) == title:
            button = ax.read(window, "AXCloseButton")
            if button is not None:
                ax.ax.AXUIElementPerformAction(button, "AXPress")
                time.sleep(0.8)
                if ax.alive(window):
                    _press(window, "Delete", "Don\u2019t Save", "Don't Save")
                    time.sleep(0.5)
    if quit_app:
        _press(ax.read(app, "AXMenuBar"), "Quit TextEdit")


def main():
    if "--stamp" in sys.argv:
        _stamp()
        return
    front = NSWorkspace.sharedWorkspace().frontmostApplication()
    started = not NSRunningApplication\
        .runningApplicationsWithBundleIdentifier_("com.apple.TextEdit").count()
    board = NSPasteboard.generalPasteboard()
    users_clip = board.stringForType_(NSPasteboardTypeString)
    folder = tempfile.mkdtemp(prefix="selfdrive-input-")
    note = os.path.join(folder, "input check.txt")
    with open(note, "w") as f:
        f.write("\n".join(f"Line {n}" for n in range(1, _LINES + 1)))
    paused = []
    watcher = Watcher(paused.append)
    channel = NativeChannel()
    try:
        watcher.start()
        NSWorkspace.sharedWorkspace().openFile_withApplication_(
            note, "TextEdit")
        time.sleep(2)
        edit = next(t for t in channel.list_targets()
                    if t.app == "TextEdit" and "input check" in t.name)
        _say("focus", channel.focus(edit))
        channel.describe(edit)
        field = next(i for i, (role, _n) in channel._numbered[edit.key]
                     .items() if role == "AXTextArea")
        _say("activate the text area", channel.activate(edit, field))

        _say("cmd+up", channel.send_key(edit, "cmd+up"))
        _say("down x3", channel.send_key(edit, "down", times=3))
        _say("cmd+right", channel.send_key(edit, "cmd+right"))
        _say("type", channel.type_text(edit, " typed, ok?"))
        print("  line 4 now:", _text(channel, edit, field).splitlines()[3])
        _say("paste two lines", channel.type_text(edit, "\npasted one\n"
                                                        "pasted two"))
        print("  lines 4 to 6:", _text(channel, edit, field)
              .splitlines()[3:6])
        print("  clipboard put back:",
              board.stringForType_(NSPasteboardTypeString) == users_clip)
        _say("cmd+z", channel.send_key(edit, "cmd+z"))
        _say("é as a character", channel.send_key(edit, "é"))

        window = channel._window(edit)
        left, top, width, height = ax.frame(window.element)
        print("  vertical bar at the start:", [
            round(ax.read(bar, "AXValue"), 3)
            for bar in ax._walk_all(window.element, limit=2000)
            if ax.read(bar, "AXRole") == "AXScrollBar"
            and ax.read(bar, "AXOrientation") == "AXVerticalOrientation"])
        _say("click", channel.click(edit, int(width / 2), int(height / 2)))
        for amount in (10, -10):
            _say(f"scroll {amount}", channel.scroll(
                edit, int(width / 2), int(height / 2), amount))
            # Down is the vertical bar's value rising, whatever the user's
            # natural scrolling setting.
            print("  vertical bar:", [
                round(ax.read(bar, "AXValue"), 3)
                for bar in ax._walk_all(window.element, limit=2000)
                if ax.read(bar, "AXRole") == "AXScrollBar"
                and ax.read(bar, "AXOrientation") == "AXVerticalOrientation"])
        _say("drag", channel.drag(edit, 40, 120, 200, 200))
        print("  selection after drag:",
              ax.read(ax.element_at(window.element, window.app, field),
                      "AXSelectedText"))
        print("presence fired on the drive's own input:", paused or "no")
        print("modifiers left held:", keyboard.modifiers_held() or "none")
    finally:
        watcher.stop()
        running = NSRunningApplication\
            .runningApplicationsWithBundleIdentifier_("com.apple.TextEdit")
        if running.count():
            close_without_saving(running[0].processIdentifier(),
                                 "input check.txt", started)
        if front is not None:
            ax.ax.AXUIElementSetAttributeValue(
                ax.app_element(front.processIdentifier()), "AXFrontmost",
                True)
        os.remove(note)
        os.rmdir(folder)


if __name__ == "__main__":
    main()
