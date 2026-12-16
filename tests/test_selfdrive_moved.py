"""`capture.moved` notices a small control changing and ignores a caret.

Sizes are in window pixels for a 1915 by 1087 window, read at the fingerprint's
320 pixel long edge, the size at which a closing dropdown is easiest to miss.
"""

import pytest

from win.selfdrive import capture, native


WINDOW_W, WINDOW_H = 1915, 1087
SCALE = 320 / WINDOW_W
WIDTH, HEIGHT = 320, round(WINDOW_H * SCALE)


def reading(*blocks):
    """A white fingerprint with black rectangles, given in window pixels."""
    bits = bytearray(b"\xff\xff\xff\x00" * WIDTH * HEIGHT)
    for left, top, width, height in blocks:
        x0, y0 = int(left * SCALE), int(top * SCALE)
        x1 = max(x0 + 1, round((left + width) * SCALE))
        y1 = max(y0 + 1, round((top + height) * SCALE))
        for y in range(y0, y1):
            for x in range(x0, x1):
                offset = (y * WIDTH + x) * 4
                bits[offset:offset + 3] = b"\x00\x00\x00"
    return capture.Fingerprint(bytes(bits), WIDTH, SCALE)


def test_an_idle_screen_has_not_moved():
    assert capture.moved(reading(), reading()) is False


def test_a_caret_is_noise():
    assert capture.moved(reading(), reading((900, 600, 2, 20))) is False


def test_a_closing_dropdown_is_noticed():
    assert capture.moved(reading((910, 460, 90, 170)), reading()) is True


def test_an_unreadable_side_cannot_tell():
    assert capture.moved(None, reading()) is None


def spot(*blocks):
    """An 80 pixel square spot around a click, read at full resolution."""
    bits = bytearray(b"\xff\xff\xff\x00" * 80 * 80)
    for left, top, width, height in blocks:
        for y in range(top, top + height):
            for x in range(left, left + width):
                bits[(y * 80 + x) * 4:(y * 80 + x) * 4 + 3] = b"\x00\x00\x00"
    return capture.Fingerprint(bytes(bits), 80, 1.0,
                               noticeable=capture._SPOT_NOTICEABLE)


def test_a_tick_at_the_spot_is_noticed():
    # Too small for the whole window to notice, which is why the spot exists.
    assert capture.moved(spot(), spot((36, 36, 8, 3), (40, 30, 3, 9))) is True


def test_a_stray_pixel_at_the_spot_is_noise():
    assert capture.moved(spot(), spot((10, 10, 2, 2))) is False


@pytest.fixture
def evidence(monkeypatch):
    """`_pointer_evidence` against readings chosen by the test."""
    readings = {}
    monkeypatch.setattr(capture, "fingerprint", lambda _h: readings["window"])
    monkeypatch.setattr(capture, "spot", lambda _h, _x, _y: readings["spot"])
    monkeypatch.setattr(native, "_SETTLE_FOR", 0)
    channel = native.NativeChannel.__new__(native.NativeChannel)

    def run(window_after, spot_after):
        readings.update(window=window_after, spot=spot_after)
        return channel._pointer_evidence(
            0, reading(), None, "clicked at 5, 5", spot=(5, 5, spot()))
    return run


def test_a_change_at_the_spot_says_so_and_claims_nothing(evidence):
    result = evidence(reading(), spot((36, 36, 8, 8)))
    assert result.landed is None
    assert "spot clicked redrew" in result.detail


def test_a_change_elsewhere_says_it_was_elsewhere(evidence):
    result = evidence(reading((910, 460, 90, 170)), spot())
    assert result.landed is None
    assert "not at the spot clicked" in result.detail


def test_no_change_anywhere_says_nothing_changed(evidence):
    result = evidence(reading(), spot())
    assert result.landed is None
    assert "nothing on screen changed" in result.detail
