"""A spot read off a picture is found again after the window moves.

  - UNCHANGED is SAME, at the same point.
  - SCROLLED is MOVED, to where the same picture now is.
  - IN TWO PLACES, or GONE, is LOST: a step never clicks a guess.
  - A PLAIN PATCH is confirmed only where it was.
"""

import numpy as np

from selfdrive import relocate


def picture(grey):
    """A (width, height, bytes) picture from a grey array, as BGRX."""
    grey = np.clip(grey, 0, 255).astype(np.uint8)
    pixels = np.stack([grey, grey, grey, np.zeros_like(grey)], axis=2)
    return grey.shape[1], grey.shape[0], pixels.tobytes()


def texture(height=300, width=400, seed=1):
    return np.random.default_rng(seed).integers(0, 256, (height, width))


def test_an_unchanged_window_is_the_same_point():
    page = texture()
    assert relocate.find(picture(page), picture(page), 200, 150) == (
        relocate.SAME, (200, 150))


def test_a_scrolled_window_moves_the_point_with_it():
    page = texture(600)
    before = page[100:400]
    after = page[160:460]
    assert relocate.find(picture(before), picture(after), 200, 150) == (
        relocate.MOVED, (200, 90))


def test_a_spot_scrolled_out_of_the_window_is_lost():
    page = texture(900)
    state, point = relocate.find(picture(page[0:300]), picture(page[500:800]),
                                 200, 150)
    assert (state, point) == (relocate.LOST, None)


def test_a_spot_in_two_places_is_lost():
    tile = texture(100, 100, seed=2)
    before = np.zeros((300, 400))
    before[100:200, 100:200] = tile
    after = np.zeros((300, 400))
    after[0:100, 0:100] = tile
    after[180:280, 250:350] = tile
    state, _point = relocate.find(picture(before), picture(after), 150, 150)
    assert state == relocate.LOST


def lines(first, count, height=18):
    """A text list: every row the same word and a two digit number, like
    Notepad's "Line 1" to "Line 100"."""
    rng = np.random.default_rng(3)

    def glyph(width):
        return np.where(rng.random((12, width)) < 0.3, 30, 250)

    word, digits = glyph(40), [glyph(9) for _ in range(10)]
    page = np.full((count * height, 300), 250.0)
    for row in range(count):
        number, top = first + row, row * height + 3
        page[top:top + 12, 16:56] = word
        page[top:top + 12, 64:73] = digits[number // 10 % 10]
        page[top:top + 12, 74:83] = digits[number % 10]
    return page


def test_rows_differing_only_in_a_number_are_told_apart():
    # Line 20 of a list scrolled by ten lines. Its neighbours share the word
    # and a digit, so they come close, but not close enough to be it.
    before, after = lines(1, 30), lines(11, 30)
    assert relocate.find(picture(before), picture(after), 45, 19 * 18 + 9) == (
        relocate.MOVED, (45, 9 * 18 + 9))


def test_a_plain_patch_is_confirmed_only_where_it_was():
    plain = np.full((300, 400), 200.0)
    assert relocate.find(picture(plain), picture(plain), 50, 50)[0] == (
        relocate.SAME)
    darker = plain.copy()
    darker[:100, :100] = 40
    assert relocate.find(picture(plain), picture(darker), 50, 50) == (
        relocate.LOST, None)


def test_a_point_by_the_edge_is_still_found():
    # Its patch is cut short by the edge, and still found.
    page = texture(600)
    assert relocate.find(picture(page[100:400]), picture(page[70:370]),
                         5, 4) == (relocate.MOVED, (5, 34))
