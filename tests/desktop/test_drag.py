"""A drag is a real drag, against a window that counts drops and motion.

Two things, neither implying the other: the pointer GENUINELY TRAVELS (a jump
from end to end is what Chromium, WebView2, Electron and CEF ignore), and the
button COMES BACK UP whatever happened, refusals included. A button left down
is invisible to somebody who cannot see the screen.
"""

import pytest
import win32api
import win32con

from selfdrive import channel as channels
from win.selfdrive import native


pytestmark = pytest.mark.desktop


@pytest.fixture(scope="module")
def window(open_window):
    return open_window("drag")


def drops(window):
    return int(window.title().split(" drops ")[1].split()[0])


def moves(window):
    return int(window.title().rsplit(" ", 1)[1])


def button_is_up():
    # GetAsyncKeyState, not GetKeyState: the latter answers from this thread's
    # own queue, which never sees a press over another process's window.
    return not win32api.GetAsyncKeyState(win32con.VK_LBUTTON) & 0x8000


def test_path_has_several_points_and_ends_on_the_destination():
    path = native._drag_path((0, 0), (240, 0))
    assert len(path) > 1
    assert path[-1] == (240, 0)


def test_drag_from_source_to_target_is_a_drop(window):
    window.focus()
    before = drops(window)
    result = window.channel.drag(window.target, *window.places["source"],
                                 *window.places["target"])
    assert drops(window) == before + 1
    assert moves(window) > 1
    assert result.landed is None
    assert button_is_up()


def test_unreadable_pixels_claim_nothing(window):
    # With no picture to compare, the Win32 witness is no evidence either: its
    # title moves for a miss as readily as for a hit. A blank capture is
    # ordinary: anything drawn through DirectComposition.
    unreadable = window.channel._pointer_evidence(
        window.hwnd, None, ("a stale reading",), "dragged")
    assert unreadable.landed is None


def test_drag_not_from_the_source_is_not_a_drop(window):
    window.focus()
    before = drops(window)
    window.channel.drag(window.target, 20, 20, *window.places["target"])
    assert drops(window) == before


@pytest.mark.parametrize("ends", [
    lambda source, target: (*source, 5000, 20),
    lambda source, target: (5000, 20, *target),
    lambda source, target: (*source, source[0] + 2, source[1] + 2),
], ids=["ends outside", "starts outside", "too short"])
def test_refused_drags(window, ends):
    window.focus()
    before = drops(window)
    with pytest.raises(channels.ChannelError):
        window.channel.drag(window.target, *ends(window.places["source"],
                                                 window.places["target"]))
    assert drops(window) == before
    assert button_is_up()
