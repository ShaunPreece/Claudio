"""macOS's reading channel (`selfdrive.channel`): other apps' windows
listed, read and listened to through the accessibility API. The Mac
counterpart of `win/selfdrive/desktop.py`; acting is `native`'s.

  - MACOS ACTIVATES APPS, NOT WINDOWS. A window is in front when its app is
    the frontmost app and the window is that app's focused window.
  - A TARGET'S KEY IS A NUMBER this channel hands out, kept for the same
    window for the life of the channel: a Mac window has no handle that
    Claude could pass back.
"""

import os

from AppKit import (
    NSApplicationActivationPolicyRegular,
    NSRunningApplication,
    NSWorkspace,
)

from applog import log as _log
from mac import main_thread
from selfdrive import reading
from selfdrive.channel import SCOPES, Channel, ChannelError, Rehearsal, Target

from . import announcements, ax, capture
from .focus import Focus


# Why a window reads as empty on a Mac.
_NOTHING_READABLE = (
    "Nothing readable in it. Chrome and apps built on Electron show their "
    "controls only once a screen reader is running, so start VoiceOver and "
    "look again. An app that draws its own controls reads as empty "
    "permanently, and looking again will not help. Use see for that one."
)


def _own_executable():
    url = NSRunningApplication.currentApplication().executableURL()
    return url.path() if url is not None else None


def _executable(running):
    url = running.executableURL()
    return url.path() if url is not None else None


def _front_pid():
    """The pid owning the frontmost ordinary window (layer 0), or None."""
    import Quartz

    listed = Quartz.CGWindowListCopyWindowInfo(
        Quartz.kCGWindowListOptionOnScreenOnly
        | Quartz.kCGWindowListExcludeDesktopElements, Quartz.kCGNullWindowID)
    for info in listed or ():
        if info.get(Quartz.kCGWindowLayer) == 0:
            return int(info[Quartz.kCGWindowOwnerPID])
    return None


class _Window:
    """A listed window: its app's pid, the app element reads go through, and
    the window element."""

    __slots__ = ("pid", "app", "element")

    def __init__(self, pid, app, element):
        self.pid = pid
        self.app = app
        self.element = element


class DesktopChannel(Channel):
    """Reads other apps' windows. Acting is a subclass's, so an action one of
    them forgets is `Channel`'s NotImplementedError."""

    def __init__(self):
        self._windows = {}   # key -> _Window
        self._keys = {}      # window element -> key
        # What each number in the last reading of a window stood for, by key,
        # so acting on a number can refuse once it names another control.
        self._numbered = {}
        self._listener = None

    # ---- targets -----------------------------------------------------------

    def _key_for(self, pid, app, element):
        key = self._keys.get(element)
        if key is None:
            key = str(len(self._keys) + 1)
            self._keys[element] = key
        self._windows[key] = _Window(pid, app, element)
        return key

    def target_for(self, handle, title):
        """`foreground`'s handle on a Mac is an app's pid, so the window is
        the one that app has in front. Claudio's own is read on the main
        thread (`native.NativeChannel.focus` says why)."""
        app = ax.app_element(int(handle))

        def front_window():
            element = (ax.read(app, "AXFocusedWindow")
                       or ax.read(app, "AXMainWindow")
                       or next(iter(ax.read(app, "AXWindows") or ()), None))
            return element, ax.name_of(element) if element is not None else ""

        element, name = (main_thread.on_main(front_window)
                         if int(handle) == os.getpid() else front_window())
        if element is None:
            raise ChannelError(f"{title or 'That app'} has no window to "
                               f"bring back.")
        key = self._key_for(int(handle), app, element)
        return Target(key, name or title, title)

    def _target_of(self, element):
        """The target for a window found other than by listing, such as one
        an open has just made, named as `list_targets` would name it."""
        pid = ax.pid_of(element)
        running = (NSRunningApplication
                   .runningApplicationWithProcessIdentifier_(pid)
                   if pid is not None else None)
        app_name = str(running.localizedName() or "") if running else ""
        key = self._key_for(pid, ax.app_element(pid), element)
        return Target(key, ax.name_of(element) or app_name, app_name)

    def _apps(self):
        """The running apps a drive may read, Claudio's own left out:
        Claudio never drives Claudio, and each of its windows is a process of
        its own, so the executable is matched as well as the pid."""
        own_pid = os.getpid()
        own_exe = _own_executable()
        for running in NSWorkspace.sharedWorkspace().runningApplications():
            if running.activationPolicy() != NSApplicationActivationPolicyRegular:
                continue
            pid = running.processIdentifier()
            if pid == own_pid or (own_exe and _executable(running) == own_exe):
                continue
            yield running

    def list_targets(self):
        targets = []
        for running in self._apps():
            pid = running.processIdentifier()
            app_name = str(running.localizedName() or "")
            app = ax.app_element(pid)
            for element in ax.read(app, "AXWindows") or ():
                # Finder lists the desktop among its windows, as a scroll area.
                if (ax.read(element, "AXRole") != "AXWindow"
                        or ax.read(element, "AXMinimized") is True):
                    continue
                title = ax.name_of(element) or app_name
                key = self._key_for(pid, app, element)
                targets.append(Target(key, title, app_name))
        return targets

    def _window(self, target):
        window = self._windows.get(str(target.key))
        if window is None:
            raise ChannelError(f"{target.key} is not a window.")
        if not ax.alive(window.element):
            raise ChannelError(
                f"The window {target.name} has closed since it was listed.")
        return window

    # ---- reading -----------------------------------------------------------

    def describe(self, target, containing=None, within=None):
        """What is on the target, as things that can be acted on
        (`selfdrive.reading.describe`). Needs no focus."""
        window = self._window(target)
        if within is not None and within not in SCOPES:
            raise ChannelError(
                f"within can only be {' or '.join(SCOPES)}, not "
                f"'{within}'.")
        scope = (ax.scope_in(window.element, window.app, within)
                 if within else None)
        try:
            found = ax.read_window(window.element, window.app, scope,
                                   containing)
        except ax.AxError as exc:
            raise ChannelError(f"Could not read the window: {exc}")
        if found.cut:
            _log(f"look: cut at {len(found)} controls")
        self._numbered[target.key] = found.signatures
        return reading.describe(self.title_of(target), found, within,
                                _NOTHING_READABLE)

    def see(self, target, grid=True):
        """With the grid, the controls the tree can place are outlined with
        their numbers, and the numbering is refreshed to match, so a number
        read off the picture is one activate accepts. When that changes what
        a number from the last look means, the picture says so."""
        window = self._window(target)
        frame = ax.frame(window.element)
        if frame is None:
            raise ChannelError("The window's position cannot be read, so it "
                               "cannot be photographed.")
        found = reading.Controls()
        renumbered = False
        if grid:
            try:
                found = ax.read_window(window.element, window.app)
            except ax.AxError as exc:
                _log(f"see: no outlines, the tree could not be read: {exc}")
            if found.cut:
                _log(f"see: cut at {len(found)} controls")
            if found:
                renumbered = found.renumbers(self._numbered.get(target.key))
                self._numbered[target.key] = found.signatures
        try:
            return capture.grab(
                window.pid, frame, self.title_of(target), grid=grid,
                marks=[(item.index, item.box) for item in found
                       if item.box is not None],
                renumbered=renumbered, cut=found.cut)
        except capture.CaptureError as exc:
            raise ChannelError(str(exc))

    def pixels(self, target):
        try:
            window = self._window(target)
        except ChannelError:
            return None
        frame = ax.frame(window.element)
        if frame is None:
            return None
        return capture.pixels(window.pid, frame, self.title_of(target))

    def point_of(self, target, index):
        """The centre of the control the last reading numbered `index`, in
        window points. Read now rather than kept from the reading, so a
        scroll since cannot send the click to where it used to be."""
        window = self._window(target)
        try:
            element = ax.element_at(window.element, window.app, index,
                                    self._expected(target, index))
        except ax.AxError as exc:
            raise ChannelError(f"Nothing was done: {exc}")
        box = ax._box(element, ax.frame(window.element))
        if box is None:
            raise ChannelError(
                f"Nothing was done: number {index} has no position on "
                f"screen. It is scrolled out of view, or the app does not say "
                f"where its controls are. Scroll it into view, or use see.")
        return (box[0] + box[2]) // 2, (box[1] + box[3]) // 2

    def _expected(self, target, index):
        expect = self._numbered.get(target.key, {}).get(index)
        if expect is None:
            raise ChannelError(
                f"Nothing was done: the last look at this window had no "
                f"number {index}. Look first, and use a number it gives you."
            )
        return expect

    def numbered(self, target, index):
        return self._numbered.get(target.key, {}).get(index)

    def read(self, target, index=None, containing=None):
        window = self._window(target)
        try:
            if index is not None:
                element = ax.element_at(window.element, window.app, index,
                                        self._expected(target, index))
                return reading.control(
                    ax.describe_whole(
                        element, reading.SEARCHED_TEXT if containing
                        else reading.CONTROL_TEXT_LIMIT),
                    containing)
            lines, cut = ax.read_text(window.element, containing)
        except ax.AxError as exc:
            raise ChannelError(f"Could not read the window: {exc}")
        return reading.read(self.title_of(target), lines, cut, containing)

    def lines(self, target, containing=None):
        window = self._window(target)
        try:
            return ax.read_text(window.element, containing)[0]
        except ax.AxError as exc:
            raise ChannelError(f"Could not read the window: {exc}")

    def title_of(self, target):
        window = self._windows.get(str(target.key))
        if window is None:
            return target.name
        return ax.name_of(window.element) or target.name

    # ---- what is in front ----------------------------------------------------

    @staticmethod
    def _front():
        """(pid, app element, focused window) of the app in front, any part
        None when it cannot be told.

        TAKEN FROM THE WINDOW LIST, front to back: NSWorkspace's
        frontmostApplication is updated by notifications on the main run
        loop, so on a drive's own thread it can still name the app that was
        in front before the drive brought another forward, and the
        system-wide element's AXFocusedApplication answers "cannot complete"
        (DevTools/selfdrive_mac_act.py)."""
        pid = _front_pid()
        if pid is None:
            return None, None, None
        app = ax.app_element(pid)
        return pid, app, ax.read(app, "AXFocusedWindow")

    def front_name(self):
        pid, app, focused = self._front()
        if pid is None:
            return ""
        running = NSRunningApplication.runningApplicationWithProcessIdentifier_(
            pid)
        app_name = str(running.localizedName() or "") if running else ""
        title = ax.name_of(focused) if focused is not None else ""
        if app_name and title and app_name.lower() not in title.lower():
            return f"{app_name}, {title}"
        # The title when it names the app: two windows of one app would
        # otherwise both be the app's name.
        return title or app_name

    def focus_in_front(self):
        _pid, app, _focused = self._front()
        focus = Focus.of(app) if app is not None else None
        return focus.describe() if focus is not None else ""

    def is_front(self, target):
        """The target is in front, or a dialog of its app is: a dialog on a
        Mac is often a window of its own. So is a menu of its app that is
        open, during which macOS names no focused window at all: without
        this a drive that opened a menu could not even close it. ANOTHER
        DOCUMENT OF THE SAME APP IS NOT, or choosing the one of two TextEdit
        documents that is behind answers "already at the front"."""
        window = self._windows.get(str(target.key))
        if window is None:
            return False
        pid, app, focused = self._front()
        if pid != window.pid:
            return False
        if focused is None:
            return ax.menu_open(app)
        return (focused == window.element
                or ax.read(focused, "AXSubrole") != "AXStandardWindow")

    def closed(self, target):
        window = self._windows.get(str(target.key))
        return window is not None and not ax.alive(window.element)

    def pid_of(self, target):
        try:
            return self._window(target).pid
        except ChannelError:
            return None

    def focus_now(self, target):
        """Focus is the target's only while its app is in front; behind, it
        belongs to whatever the user is in."""
        if not self.is_front(target):
            return None
        return Focus.of(self._window(target).app)

    def focus_left(self, target, field):
        """One read of the focused element while it is still `field`'s,
        where a full `Focus` is half a dozen, each a round trip into an app
        that is busy taking the user's keys and answering VoiceOver."""
        window = self._windows.get(str(target.key))
        if window is None or _front_pid() != window.pid:
            return None
        if ax.read(window.app, "AXFocusedUIElement") == field.element:
            return None
        return super().focus_left(target, field)

    def windows_of(self, target):
        window = self._window(target)
        found = {}
        for element in ax.read(window.app, "AXWindows") or ():
            if element == window.element:
                continue
            key = self._key_for(window.pid, window.app, element)
            found[key] = ax.name_of(element)
        return found

    def window_in_front(self, target):
        window = self._window(target)
        pid, _app, focused = self._front()
        if pid != window.pid or focused is None or focused == window.element:
            return None
        return ax.name_of(focused) or None

    # ---- listening -----------------------------------------------------------

    def listen(self, target):
        """Listening is reading, so a rehearsal does it for real."""
        if self._listener is not None:
            self._listener.stop()
            self._listener = None
        if target is None:
            return
        try:
            window = self._window(target)
        except ChannelError:
            return
        self._listener = announcements.Listener(window.pid)
        self._listener.start()

    def heard(self):
        return self._listener.take() if self._listener is not None else []

    def heard_settled(self):
        return (self._listener.take_settled() if self._listener is not None
                else [])


class RehearsalChannel(Rehearsal, DesktopChannel):
    """The desktop read for real, with every action recorded and none
    performed (`selfdrive.channel.Rehearsal`)."""
