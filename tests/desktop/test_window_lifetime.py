"""A target window closes itself once the test's end of its pipe closes, which
happens however the test process ends, so a run killed part way leaves no
window behind on the user's desktop.
"""

import os
import subprocess
import sys

import pytest


pytestmark = pytest.mark.desktop

_SCRIPT = os.path.join(os.path.dirname(__file__), "target_windows.py")


def test_window_closes_when_its_pipe_closes():
    process = subprocess.Popen(
        [sys.executable, _SCRIPT, "mouse"], stdin=subprocess.PIPE,
        stdout=subprocess.PIPE, text=True, encoding="utf-8")
    try:
        for line in process.stdout:
            if line.split() == ["READY"]:
                break
        process.stdin.close()
        assert process.wait(5) == 0
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(5)
