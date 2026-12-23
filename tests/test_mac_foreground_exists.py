"""A Mac window's handle is its app's process, and it exists while that
process runs, read from any thread. Another app is brought forward through
the accessibility API when macOS ignores the activation."""

import os
import subprocess
import sys
import threading

import pytest


pytest.importorskip("AppKit")

from mac import foreground  # noqa: E402


def test_a_running_process_exists_from_any_thread():
    seen = []
    thread = threading.Thread(
        target=lambda: seen.append(foreground.window_exists(os.getpid())))
    thread.start()
    thread.join(5)
    assert seen == [True]


def test_a_process_that_has_ended_does_not():
    ended = subprocess.Popen([sys.executable, "-c", "pass"])
    ended.wait(10)
    assert not foreground.window_exists(ended.pid)
    assert not foreground.window_exists(None)


class App:
    """An app that comes forward for `activated` when it is asked to."""

    def __init__(self, activated):
        self.activated = activated
        self.active = False

    def activateWithOptions_(self, _options):
        self.active = self.activated
        # macOS says yes to a request it goes on to ignore.
        return True

    def isActive(self):
        return self.active


@pytest.mark.parametrize("activated, taken", [(True, []), (False, [77])])
def test_an_activation_macos_ignores_is_followed_by_taking_the_front(
        monkeypatch, activated, taken):
    app, asked = App(activated), []

    def take(pid):
        asked.append(pid)
        app.active = True

    monkeypatch.setattr(foreground, "_app", lambda _pid: app)
    monkeypatch.setattr(foreground, "_take_front", take)
    assert foreground.bring_forward(77) is True
    assert asked == taken


def test_an_app_that_never_comes_forward_is_not_said_to_have(monkeypatch):
    monkeypatch.setattr(foreground, "_app", lambda _pid: App(False))
    monkeypatch.setattr(foreground, "_take_front", lambda _pid: None)
    monkeypatch.setattr(foreground, "_TAKE_WAIT", 0.05)
    assert foreground.bring_forward(77) is False
