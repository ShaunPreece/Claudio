"""How long the focused app takes to answer a screen reader, every 50 ms.

An app slow to answer a screen reader freezes the whole PC, under NVDA and
under Narrator alike, while every processor sits idle. A screen reader passes
on no keys while it waits for an app to answer it, and waiting costs nothing,
so processor meters cannot see the freeze. This asks the same kind of
question a screen reader asks, from a process of its own, and times the
answer: when the app stalls, so does this, and the longest answer is the
length of the freeze.

The question is the smallest there is: which element has focus, and what is
it called. It changes nothing, sends no input and opens no window.

    .venv\\Scripts\\python.exe DevTools\\uia_latency.py [seconds] [file]

Watches for that long (default 120), writing every answer that took longer
than STALL_MS the moment it comes back, with the process that was in front,
so the file can be read at any point and the watch stopped as soon as the
test is done. The longest so far is written alongside each one. Times
are also given on the monotonic clock, which is the one Claudio's stream
logs use, so a stall can be matched to the window's own record.
"""

import ctypes
import os
import sys
import time
from ctypes import wintypes


sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "Project"))

from win.selfdrive import apps, uia


EVERY = 0.05
STALL_MS = 150

_user32 = ctypes.windll.user32


def in_front():
    hwnd = _user32.GetForegroundWindow()
    pid = wintypes.DWORD()
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return apps.process_name(pid.value) or "?"


def ask():
    """One round of the question. Returns the focused element's name, or the
    error, since a refusal is as much an answer as a name."""
    try:
        element = uia.automation().focused_element()
        try:
            return element.name()
        finally:
            element.release()
    except Exception as exc:
        return f"<{type(exc).__name__}: {exc}>"


def main(argv):
    seconds = float(argv[0]) if argv else 120.0
    out = open(argv[1], "w", encoding="utf-8") if len(argv) > 1 else sys.stdout
    began = time.monotonic()
    print(f"watching from monotonic {began:.3f}; answers slower than "
          f"{STALL_MS} ms:", file=out, flush=True)
    longest = 0.0
    while time.monotonic() - began < seconds:
        front = in_front()
        asked = time.monotonic()
        name = ask()
        took = time.monotonic() - asked
        if took * 1000 > STALL_MS:
            longest = max(longest, took)
            print(f"  {asked - began:7.2f}s (mono {asked:.3f})  "
                  f"{took * 1000:7.0f} ms  {front}  focus: {str(name)[:60]!r}"
                  f"  (longest so far {longest * 1000:.0f} ms)",
                  file=out, flush=True)
        rest = EVERY - (time.monotonic() - asked)
        if rest > 0:
            time.sleep(rest)
    print("--- the watch ran its full length", file=out, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
