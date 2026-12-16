"""Opens the windows in `target_windows.py` and drives them with the real channel.

Every test here opens windows, and most take the foreground and move the real
mouse, so every module sets `pytestmark = pytest.mark.desktop` and runs only on
request.

EACH TEST IS ANNOUNCED ALOUD in Self Drive's own voice before it acts, and the
outcome after. The machine is taken over for the length of the run, and a
blind user hearing nothing cannot tell a test from something gone wrong.
Unlike the silenced cues in the top-level conftest, these words are the point.
"""

import json
import os
import subprocess
import sys
import time

import pytest

import display_scaling


# Before anything creates a window or reads a coordinate, as the app does it.
display_scaling.declare()

import win32api  # noqa: E402
import win32gui  # noqa: E402

from selfdrive import channel as channels  # noqa: E402
from win.selfdrive import native, speech  # noqa: E402


# Taken at import, before the top-level conftest swaps in a silencer that does
# nothing: these announcements are meant to cut through the reader.
_real_silencer = speech.silencer

_SCRIPT = os.path.join(os.path.dirname(__file__), "target_windows.py")


class _Announcer:
    """Speaks through `speech.detect`, which returns once the words are said,
    so a test never acts over its own announcement.

    The reader is silenced only through an API. `CtrlTapSilencer` is not used:
    its Ctrl would reach the target window, and the keyboard tests count keys.
    """

    def __init__(self):
        self.voice = speech.detect()
        reader = _real_silencer()
        self.reader = (None if isinstance(reader, speech.CtrlTapSilencer)
                       else reader)
        self.passed = self.failed = 0

    def say(self, text):
        if self.voice is None:
            return
        try:
            if self.reader is not None:
                self.reader.silence()
            self.voice.speak(text)
        except Exception as exc:
            # Not fatal: the run is still worth finishing unannounced.
            print(f"announce failed: {type(exc).__name__}: {exc}", file=sys.stderr)


# Created at the first desktop test, never at collection: this conftest loads
# for every run, and the ordinary run deselects everything here.
_announcer = None


def _spoken_name(item):
    area = item.module.__name__.rsplit(".", 1)[-1].removeprefix("test_")
    test = item.originalname.removeprefix("test_")
    return f"{area.replace('_', ' ')}: {test.replace('_', ' ')}"


def pytest_runtest_setup(item):
    global _announcer
    if item.get_closest_marker("desktop") is None:
        return
    if _announcer is None:
        _announcer = _Announcer()
        _announcer.say("Desktop tests starting. They take the mouse and "
                       "keyboard until they finish.")
    _announcer.say(_spoken_name(item))


def pytest_runtest_logreport(report):
    if _announcer is None:
        return
    # A window that never opens fails in setup, not in the test itself.
    if report.failed:
        _announcer.failed += 1
        _announcer.say("Failed.")
    elif report.passed and report.when == "call":
        _announcer.passed += 1


def pytest_sessionfinish(session):
    if _announcer is None:
        return
    _announcer.say(f"Desktop tests finished. {_announcer.passed} passed, "
                   f"{_announcer.failed} failed. You have the machine back.")


class TargetWindow:
    """One of the windows in `target_windows.py`, running in its own process."""

    def __init__(self, kind):
        from target_windows import TITLES

        self.prefix = TITLES[kind]
        self.process = subprocess.Popen(
            [sys.executable, _SCRIPT, kind], stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, text=True, encoding="utf-8")
        # The caller records the window only once it is built, so a window
        # that fails here is closed here, or its process outlives the run.
        try:
            self.places = {}
            for line in self.process.stdout:
                words = line.split()
                if words == ["READY"]:
                    break
                if words[:1] == ["AT"]:
                    self.places[words[1]] = tuple(int(v) for v in words[2:])
            self.hwnd = self._find(time.monotonic() + 10)
            assert self.hwnd, f"{self.prefix} never appeared"
            self.channel = native.NativeChannel()
            # Named by hand: list_targets filters out our own executable so
            # that Claudio never drives Claudio, which is also why a self-test
            # must name its target directly.
            self.target = channels.Target(self.hwnd, self.prefix)
            self.focus()
        except BaseException:
            self.close()
            raise

    def _find(self, deadline):
        while time.monotonic() < deadline:
            found = []

            def visit(hwnd, _):
                if (win32gui.IsWindowVisible(hwnd)
                        and win32gui.GetWindowText(hwnd).startswith(self.prefix)):
                    found.append(hwnd)

            win32gui.EnumWindows(visit, None)
            if found:
                return found[0]
            time.sleep(0.05)
        return None

    def focus(self):
        result = self.channel.focus(self.target)
        time.sleep(0.3)
        return result

    def title(self):
        return win32gui.GetWindowText(self.hwnd)

    def ask(self, command):
        self.process.stdin.write(command + "\n")
        self.process.stdin.flush()
        return self.process.stdout.readline().strip()

    def value(self):
        return json.loads(self.ask("value"))

    def close(self):
        self.process.terminate()
        self.process.wait(5)


@pytest.fixture(scope="module")
def open_window():
    """Open a target window for the module; the cursor is put back afterwards."""
    cursor = win32api.GetCursorPos()
    opened = []

    def opener(kind):
        opened.append(TargetWindow(kind))
        return opened[-1]

    yield opener
    for window in opened:
        window.close()
    win32api.SetCursorPos(cursor)
