"""A dialog the target opened counts as the target being in front.

A dialog is a separate top-level window, so comparing the foreground with the
target alone would refuse every action inside Settings, a file picker or a
message box. Run against a fake window graph: owners and roots by handle.
"""

import pytest

from win.selfdrive import windows


FRAME = 100
CHILD = 101        # a control inside the frame
DIALOG = 200       # owned by the frame
SUB_DIALOG = 300   # opened from the dialog
POPUP = 400        # owned by a control inside the frame
STRANGER = 900     # another app's window

OWNERS = {DIALOG: FRAME, SUB_DIALOG: DIALOG, POPUP: CHILD}
ROOTS = {CHILD: FRAME}


@pytest.fixture
def front(monkeypatch):
    state = {"front": FRAME}
    monkeypatch.setattr(windows.win32gui, "GetForegroundWindow",
                        lambda: state["front"])
    monkeypatch.setattr(windows.win32gui, "GetWindow",
                        lambda hwnd, _which: OWNERS.get(hwnd, 0))
    monkeypatch.setattr(windows.win32gui, "GetAncestor",
                        lambda hwnd, _which: ROOTS.get(hwnd, hwnd))

    def put(hwnd):
        state["front"] = hwnd

    return put


@pytest.mark.parametrize("window, expected", [
    (FRAME, True),
    (DIALOG, True),
    (SUB_DIALOG, True),
    (POPUP, True),
    (STRANGER, False),
    (0, False),
], ids=["the frame", "its dialog", "a dialog of its dialog",
        "a popup of a control in it", "another app", "nothing in front"])
def test_in_front(front, window, expected):
    front(window)
    assert windows.in_front(FRAME) is expected


def test_the_frame_is_not_in_front_of_its_own_dialog(front):
    # Ownership runs one way: with the frame in front, the dialog is not.
    front(FRAME)
    assert windows.in_front(DIALOG) is False
