"""macOS's hold on sleep (`stay_awake`).

`caffeinate -i` rather than an IOKit power assertion: the assertion would need
CoreFoundation strings through ctypes for the same effect, and `-w` ties the
hold to this process, so it lapses on its own if Claudio dies holding it.
`pmset -g assertions` lists it under caffeinate. Only idle sleep is held off;
the display still sleeps.
"""

import os
import subprocess

from applog import log


def hold(reason):
    try:
        return subprocess.Popen(["caffeinate", "-i", "-w", str(os.getpid())],
                                stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL)
    except OSError as exc:
        log(f"stay awake: no caffeinate ({exc})", name="voice")
        return None


def release(handle):
    handle.terminate()
    try:
        handle.wait(timeout=2)
    except subprocess.TimeoutExpired:
        handle.kill()
