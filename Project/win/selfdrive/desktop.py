"""Windows' reading channel (`selfdrive.channel`): the real desktop listed,
read and photographed through EnumWindows, UI Automation and the window's own
pixels. `NativeChannel` (native.py) acts on what this reads, and
`RehearsalChannel` reads it and acts on nothing."""

import os
import sys
import time

import win32con
import win32gui
import win32process

from applog import log as _log
from selfdrive import reading
from selfdrive.channel import SCOPES, Channel, ChannelError, Rehearsal, Target
from selfdrive.names import fold

from . import announcements, apps, capture, tray, uia
from .windows import in_front, on_screen


# Window classes that are always on screen and never a target.
_SKIP_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Windows.UI.Core.CoreWindow"}

# The frame every Store app is hosted in. A suspended Store app reads as an
# empty tree, and one just brought forward goes on reading empty for a moment
# while it resumes: Settings reads empty on the first look straight after it
# comes to the front, and in full on the next.
_STORE_FRAME = "ApplicationFrameWindow"
_RESUME_FOR = 3.0
_RESUME_POLL = 0.25

# What a window with no controls at all is said to be. Two causes on
# Windows, and only one is helped by looking again.
_NOTHING_READABLE = (
    "Nothing readable in it. Two different causes, worth telling "
    "apart: a Store app reads as empty while it is suspended, "
    "which it is whenever it is not the window in front, so bring "
    "it forward and look again. An application that draws its own "
    "controls reads as empty permanently, and looking again will "
    "not help. Use see for that one."
)

# How a Windows notification popup shows itself in the foreground: the
# process that draws toasts, and the title of their window.
_NOTIFICATION_HOSTS = {"shellexperiencehost.exe"}
_NOTIFICATION_TITLES = {"New notification"}

# The window inside a Store app's frame that belongs to the app itself.
_STORE_CORE = "Windows.UI.Core.CoreWindow"


def _owning_app(hwnd, path):
    """The name of the program a window belongs to, or "".

    A STORE APP'S FRAME BELONGS TO ApplicationFrameHost.exe, which would name
    every Store app "Application Frame Host". The app is the process of the
    core window inside the frame. A minimised or suspended Store app may have
    no core window in its frame, and then nothing is said rather than the
    host's name.
    """
    if win32gui.GetClassName(hwnd) == _STORE_FRAME:
        core = win32gui.FindWindowEx(hwnd, 0, _STORE_CORE, None)
        if not core:
            return ""
        path = apps.image_path(win32process.GetWindowThreadProcessId(core)[1])
    return apps.app_name(path) if path else ""


class DesktopChannel(Channel):
    """Reads the real desktop: enumeration, the own-app filter and both ways
    of looking. Acting is a subclass's, so an action one of them forgets is
    `Channel`'s NotImplementedError rather than another subclass's
    behaviour."""

    def __init__(self):
        # What each number in the last reading of a window stood for, by
        # window handle, so acting on a number can refuse once it no longer
        # names the same control.
        self._numbered = {}
        # What each window's live regions said when a dialog opened over it,
        # by window handle. See `NativeChannel._moved`.
        self._live_before = {}
        self._listener = None

    def list_targets(self):
        targets = []
        own_pid = os.getpid()
        # Claudio never drives Claudio. Matching the EXECUTABLE as well as the
        # pid covers the user's other project windows, which are separate
        # processes.
        own_image = os.path.basename(sys.executable).lower()

        def visit(hwnd, _):
            if not on_screen(hwnd):
                return
            title = win32gui.GetWindowText(hwnd)
            if not title:
                return
            if win32gui.GetClassName(hwnd) in _SKIP_CLASSES:
                return
            # An owned window is a dialog of something already listed.
            if win32gui.GetWindow(hwnd, win32con.GW_OWNER):
                return
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            if pid == own_pid:
                return
            path = apps.image_path(pid)
            if own_image and os.path.basename(path) == own_image:
                return
            targets.append(Target(hwnd, title, _owning_app(hwnd, path)))

        win32gui.EnumWindows(visit, None)
        return targets

    @staticmethod
    def _target_of(hwnd):
        """The target for a window found other than by listing, such as one
        an open has just made, named as `list_targets` would name it."""
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        return Target(hwnd, win32gui.GetWindowText(hwnd),
                      _owning_app(hwnd, apps.image_path(pid)))

    def _hwnd(self, target):
        try:
            hwnd = int(target.key)
        except (TypeError, ValueError):
            raise ChannelError(f"{target.key} is not a window.")
        if not win32gui.IsWindow(hwnd):
            raise ChannelError(
                f"The window {target.name} has closed since it was listed."
            )
        return hwnd

    def describe(self, target, containing=None, within=None):
        """What is on the target, as things that can be acted on
        (`selfdrive.reading.describe`). Needs no focus, so it works before
        the window is brought forward."""
        hwnd = self._hwnd(target)
        if within is not None and within not in SCOPES:
            raise ChannelError(
                f"within can only be {' or '.join(SCOPES)}, not "
                f"'{within}'.")
        try:
            found = self._read_resumed(hwnd, within, containing)
        except uia.UiaError as exc:
            raise ChannelError(f"Could not read the window: {exc}")
        self._numbered[hwnd] = found.signatures
        return reading.describe(win32gui.GetWindowText(hwnd), found, within,
                                _NOTHING_READABLE)

    def listen(self, target):
        """Listening is reading, so a rehearsal does it for real."""
        if self._listener is not None:
            self._listener.stop()
            self._listener = None
        if target is None:
            return
        try:
            hwnd = self._hwnd(target)
        except ChannelError:
            return
        self._listener = announcements.Listener(hwnd)
        self._listener.start()

    def heard(self):
        return self._listener.take() if self._listener is not None else []

    def heard_settled(self):
        return (self._listener.take_settled() if self._listener is not None
                else [])

    def _expected(self, hwnd, index):
        """What the last reading of this window numbered `index`. A number
        that reading never gave out is a guess, and is refused."""
        expect = self._numbered.get(hwnd, {}).get(index)
        if expect is None:
            raise ChannelError(
                f"Nothing was done: the last look at this window had no "
                f"number {index}. Look first, and use a number it gives you."
            )
        return expect

    def title_of(self, target):
        try:
            return win32gui.GetWindowText(self._hwnd(target)) or target.name
        except (ChannelError, win32gui.error):
            return target.name

    def front_name(self):
        front = win32gui.GetForegroundWindow()
        if not front:
            return ""
        try:
            title = win32gui.GetWindowText(front)
            pid = win32process.GetWindowThreadProcessId(front)[1]
            app = _owning_app(front, apps.image_path(pid))
            _log(f"in front instead: {front} {title!r}, app {app!r}, "
                      f"class {win32gui.GetClassName(front)}")
        except win32gui.error:
            return ""
        if app and title and app.lower() not in title.lower():
            return f"{app}, {title}"
        # The title when it names the app: two windows of one app would
        # otherwise both be "Notepad", and the refusal naming them says
        # nothing.
        return title or app

    def focus_in_front(self):
        focus = uia.focus_in()
        return focus.describe() if focus is not None else ""

    def notification_in_front(self):
        front = win32gui.GetForegroundWindow()
        if not front:
            return False
        try:
            title = win32gui.GetWindowText(front)
            pid = win32process.GetWindowThreadProcessId(front)[1]
        except win32gui.error:
            return False
        exe = apps.process_name(pid)
        return title in _NOTIFICATION_TITLES or exe in _NOTIFICATION_HOSTS

    def numbered(self, target, index):
        try:
            hwnd = self._hwnd(target)
        except ChannelError:
            return None
        return self._numbered.get(hwnd, {}).get(index)

    def lines(self, target, containing=None):
        return self._read_text(self._hwnd(target), containing).lines

    def focus_now(self, target):
        # Focus is only the target's while it is in front; behind, it belongs
        # to whatever the user is in.
        if not in_front(self._hwnd(target)):
            return None
        return uia.focus_in()

    def windows_of(self, target):
        hwnd = self._hwnd(target)
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        return {
            window: title for window, title in apps.window_titles().items()
            if window != hwnd
            and win32process.GetWindowThreadProcessId(window)[1] == pid
        }

    def window_in_front(self, target):
        return self.windows_of(target).get(win32gui.GetForegroundWindow())

    @staticmethod
    def _read_text(hwnd, containing):
        try:
            return uia.read_text(hwnd, containing)
        except uia.UiaError as exc:
            raise ChannelError(f"Could not read the window: {exc}")

    def read(self, target, index=None, containing=None):
        """Read for real, like `describe`: it touches nothing."""
        hwnd = self._hwnd(target)
        if index is not None:
            try:
                return reading.control(
                    uia.read_control(
                        hwnd, index, self._expected(hwnd, index),
                        reading.SEARCHED_TEXT if containing
                        else reading.CONTROL_TEXT_LIMIT),
                    containing)
            except uia.UiaError as exc:
                raise ChannelError(f"Could not read the window: {exc}")
        found = self._read_text(hwnd, containing)
        return reading.read(win32gui.GetWindowText(hwnd), found.lines,
                            found.cut, containing)

    @staticmethod
    def _read_resumed(hwnd, within=None, containing=None):
        """Read the window, giving a Store app in front time to resume.

        Only a Store frame that is IN FRONT is waited for. Behind, it stays
        suspended however long it is given; and an app that draws its own
        controls reads empty for good, so waiting on it would slow every look.
        """
        def read():
            scope = uia.scope_in(hwnd, within) if within else None
            return uia.read_window(hwnd, scope, containing)

        found = read()
        if (found.signatures or win32gui.GetClassName(hwnd) != _STORE_FRAME
                or win32gui.GetForegroundWindow() != hwnd):
            return found
        deadline = time.monotonic() + _RESUME_FOR
        while not found.signatures and time.monotonic() < deadline:
            time.sleep(_RESUME_POLL)
            found = read()
        return found

    def see(self, target, grid=True):
        """With the grid, the controls the tree can place are outlined with
        their numbers, and the numbering is refreshed to match: a number read
        off the picture is then one activate accepts. When that changes what a
        number from the last look means, the picture says so, or a number
        remembered from the look presses a different control."""
        hwnd = self._hwnd(target)
        found = reading.Controls()
        renumbered = False
        if grid:
            try:
                found = uia.boxes(hwnd, hit_test=in_front(hwnd))
            except (uia.UiaError, OSError) as exc:
                _log(f"see: no outlines, the tree could not be read: {exc}")
            if found:
                renumbered = found.renumbers(self._numbered.get(hwnd))
                self._numbered[hwnd] = found.signatures
        try:
            return capture.grab(
                hwnd, grid=grid,
                marks=[(item.index, item.box) for item in found
                       if item.box is not None],
                hidden=sum(item.covered for item in found),
                renumbered=renumbered, cut=found.cut)
        except capture.CaptureError as exc:
            raise ChannelError(str(exc))

    def pixels(self, target):
        try:
            return capture.pixels(self._hwnd(target))
        except ChannelError:
            return None

    def pid_of(self, target):
        try:
            _, pid = win32process.GetWindowThreadProcessId(self._hwnd(target))
        except ChannelError:
            return None
        return pid or None

    def point_of(self, target, index):
        """The centre of the control the last reading numbered `index`, in
        client coordinates. Read now rather than kept from the reading, so a
        scroll since cannot send the click to where it used to be."""
        hwnd = self._hwnd(target)
        try:
            box = uia.box_of(hwnd, index, self._expected(hwnd, index))
        except uia.UiaError as exc:
            raise ChannelError(str(exc))
        if box is None:
            raise ChannelError(
                f"Nothing was done: number {index} has no position on screen. "
                f"It is scrolled out of view, or the app does not say where "
                f"its controls are. Scroll it into view, or use see.")
        return (box[0] + box[2]) // 2, (box[1] + box[3]) // 2

    def is_front(self, target):
        try:
            return in_front(int(target.key))
        except (TypeError, ValueError):
            return False

    def closed(self, target):
        try:
            return not win32gui.IsWindow(int(target.key))
        except (TypeError, ValueError):
            return False

    def list_tray(self):
        """Claudio's own icon is left out: Claudio never drives Claudio."""
        return [label for label in tray.icons()
                if not fold(label).startswith("claudio")]


class RehearsalChannel(Rehearsal, DesktopChannel):
    """The desktop read for real, with every action recorded and none
    performed (`selfdrive.channel.Rehearsal`)."""
