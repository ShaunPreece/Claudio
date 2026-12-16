"""The hidden-desktop runner leaves nothing running when it is stopped part
way: a process left on a desktop nobody can see is never found again."""

import _thread
import os
import signal
import sys
import tempfile
import threading
import time

import pytest
import pywintypes
import win32api
import win32con
import win32event


sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "DevTools"))

import run_silent_tests


_CHILD = """
import subprocess, sys, time
grandchild = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
with open(sys.argv[1], "w") as f:
    f.write(f"{grandchild.pid}")
time.sleep(60)
"""


def _still_running(pid):
    try:
        handle = win32api.OpenProcess(win32con.SYNCHRONIZE, False, pid)
    except pywintypes.error:
        return False
    try:
        return (win32event.WaitForSingleObject(handle, 5000)
                == win32event.WAIT_TIMEOUT)
    finally:
        handle.Close()


@pytest.fixture
def ctrl_c_raises():
    """Python's own Ctrl+C handler for the test. The suite's wx.App clears
    SIGINT to the default, and `interrupt_main` then does nothing."""
    previous = signal.signal(signal.SIGINT, signal.default_int_handler)
    yield
    signal.signal(signal.SIGINT, previous)


@pytest.mark.usefixtures("ctrl_c_raises")
def test_a_stopped_run_kills_the_whole_tree(tmp_path):
    started = tmp_path / "grandchild.txt"
    # A file, because cmd's command line cannot carry a multi-line script.
    child = tmp_path / "child.py"
    child.write_text(_CHILD, encoding="utf-8")

    def stop_once_started():
        deadline = time.monotonic() + 30
        # Opening the file creates it before the pid is written, so wait for
        # the text.
        while (not (started.exists() and started.read_text())
               and time.monotonic() < deadline):
            time.sleep(0.05)
        _thread.interrupt_main()

    threading.Thread(target=stop_once_started, daemon=True).start()
    before = set(os.listdir(tempfile.gettempdir()))
    with pytest.raises(KeyboardInterrupt):
        run_silent_tests.run_hidden(
            [sys.executable, str(child), str(started)])
    grandchild = int(started.read_text())
    assert not _still_running(grandchild)
    left = set(os.listdir(tempfile.gettempdir())) - before
    assert not [name for name in left if name.startswith("claudio-hidden-")]


def test_a_finished_run_returns_its_output():
    code, output = run_silent_tests.run_hidden(
        [sys.executable, "-c", "print('hello'); raise SystemExit(3)"])
    assert (code, output.strip()) == (3, "hello")
