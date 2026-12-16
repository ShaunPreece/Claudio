"""Photograph a window and write the PNG out, so the picture can be looked at.

Read-only: it starts nothing, moves nothing and clicks nothing, so it is safe
to run against whatever the user already has open.

    python DevTools\\selfdrive_capture_check.py            list the windows
    python DevTools\\selfdrive_capture_check.py notepad    photograph one

Checks the three things that are silent when wrong: that the picture is the
CLIENT area and not the whole window, that it is the right way up and the right
colour, and that a scaled capture still carries a legible grid.
"""

import os
import sys


sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "Project"))

import display_scaling


# Before anything reads a coordinate: without it Windows reports a virtualised
# size on a scaled display and the capture is of the wrong region entirely.
display_scaling.declare()

import win32gui  # noqa: E402

from win.selfdrive import capture  # noqa: E402


def windows():
    found = []

    def visit(hwnd, _):
        if win32gui.IsWindowVisible(hwnd) and win32gui.GetWindowText(hwnd):
            found.append((hwnd, win32gui.GetWindowText(hwnd)))

    win32gui.EnumWindows(visit, None)
    return found


def main():
    if len(sys.argv) < 2:
        for hwnd, title in windows():
            print(f"{hwnd}: {title}")
        print("\nPass part of a title to photograph one.")
        return 0
    wanted = sys.argv[1].lower()
    match = next((w for w in windows() if wanted in w[1].lower()), None)
    if match is None:
        print(f"Nothing open matches {sys.argv[1]!r}.")
        return 1
    hwnd, title = match
    shot = capture.grab(hwnd)
    out = os.path.join(os.path.dirname(__file__), "capture-check.png")
    with open(out, "wb") as handle:
        handle.write(shot.png)
    print(f"{title}")
    print(f"  client {shot.width} by {shot.height}, "
          f"scaled to {int(shot.width * shot.scale)} by "
          f"{int(shot.height * shot.scale)} ({shot.source})")
    print(f"  grid {shot.grid.spacing}px, {shot.grid.columns} by "
          f"{shot.grid.rows} cells; centre of B2 is {shot.grid.cell(1, 1)}")
    print(f"  {len(shot.png)} bytes of PNG written to {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
