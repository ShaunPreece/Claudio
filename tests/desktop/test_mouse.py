"""The mouse lands where it says, against a window that counts its own clicks.

THE NEGATIVE CONTROL is the half that matters: a click on empty space must NOT
count, or a test passes by clicking anywhere, because a window that repaints for
its own reasons looks exactly like one that was hit.
"""

import pytest

from selfdrive import channel as channels
from win.selfdrive import capture


pytestmark = pytest.mark.desktop


@pytest.fixture(scope="module")
def window(open_window):
    return open_window("mouse")


def clicks(window):
    return int(window.title().rsplit(" ", 1)[1])


def test_unchanged_screen_reads_as_unchanged(window):
    # A blinking caret breaks an exact-match comparison, measured at five runs
    # in twelve.
    fingerprint = capture.fingerprint
    assert not capture.moved(fingerprint(window.hwnd), fingerprint(window.hwnd))


def test_click_on_the_button_counts(window):
    window.focus()
    before = clicks(window)
    result = window.channel.click(window.target, *window.places["button"])
    assert clicks(window) == before + 1
    # The title PROVES the click landed. The channel must not claim to know:
    # every signal it can read fires for a miss as readily as for a hit.
    assert result.landed is None


def test_click_on_empty_space_does_not_count(window):
    window.focus()
    before = clicks(window)
    result = window.channel.click(window.target, 20, 20)
    assert clicks(window) == before
    assert result.landed is None


def test_double_click_counts_twice(window):
    window.focus()
    before = clicks(window)
    window.channel.click(window.target, *window.places["button"], count=2)
    assert clicks(window) == before + 2


def test_scroll_moves_the_list(window):
    # Asserted on a scroll rather than a click: a button taking focus moves a
    # one pixel ring, which no downscale can promise to catch.
    window.focus()
    before = capture.fingerprint(window.hwnd)
    result = window.channel.scroll(window.target, *window.places["scroller"], 5)
    assert result.landed is True
    assert capture.moved(before, capture.fingerprint(window.hwnd))


def test_click_outside_the_window_is_refused(window):
    window.focus()
    with pytest.raises(channels.ChannelError):
        window.channel.click(window.target, 5000, 20)


def test_unknown_button_is_refused(window):
    window.focus()
    with pytest.raises(channels.ChannelError):
        window.channel.click(window.target, *window.places["button"],
                             button="wheel")
