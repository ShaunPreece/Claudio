"""A Mac window's handle is its app's process, and it exists while that
process runs, read from any thread."""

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
