"""Finding a spot in a window again after the window has moved under it.

A step that clicks a point read off a picture depends on what was at that
point. When a question has been up, the window may have scrolled or redrawn
meanwhile, so the patch of picture around the point is looked for in a fresh
picture, and the click follows it.

Pictures are (width, height, bytes) with four bytes a pixel, top down, as
the platform's `Channel.pixels` gives them. Only numpy, so it is shared.

  - FOUND ONCE, CLEARLY, OR NOT AT ALL. A patch that matches in two places
    (a list of identical rows) or matches nowhere well is "lost", and the
    step is refused: clicking the better of two equal guesses is clicking at
    random.
  - A PATCH WITH NOTHING IN IT (plain background) can only be confirmed where
    it was, since it matches everywhere.
"""

import numpy as np


SAME = "same"
MOVED = "moved"
LOST = "lost"

# Half the side of the patch looked for, in window pixels. Big enough to hold
# a control's edge and its label, small enough that the rest of the window
# moving does not matter.
RADIUS = 24

# Grey levels, out of 255. A patch whose spread is below this is plain.
_PLAIN = 6.0
# Mean difference per pixel below which a patch is unchanged where it was:
# above font smoothing and a blinking caret's share of a patch.
_UNCHANGED = 3.0
# Matching error, as a share of the patch's own variance, below which a match
# is good. The match is the only one when the next best place is not good
# itself and is `_CLEARER` times worse. No fixed bar higher than `_GOOD`: rows
# of a list that differ only in a number score about 0.15 against each other
# (Notepad lines "Line 19" to "Line 27"), and a bar of 0.25 refuses an exact
# match among them.
_GOOD = 0.08
_CLEARER = 3


def _grey(picture):
    width, height, data = picture
    pixels = np.frombuffer(data, dtype=np.uint8).reshape(height, width, 4)
    # Luma from B, G and R, in that order in the buffer.
    return (pixels[:, :, 2] * 0.299 + pixels[:, :, 1] * 0.587
            + pixels[:, :, 0] * 0.114)


def _box(width, height, x, y):
    left, top = max(0, x - RADIUS), max(0, y - RADIUS)
    right, bottom = min(width, x + RADIUS + 1), min(height, y + RADIUS + 1)
    return left, top, right, bottom


def find(before, after, x, y):
    """(SAME, MOVED or LOST, (x, y) now or None) for the point (x, y) of
    `before`, looked for in `after`."""
    old, new = _grey(before), _grey(after)
    left, top, right, bottom = _box(old.shape[1], old.shape[0], x, y)
    if right <= left or bottom <= top:
        return LOST, None
    patch = old[top:bottom, left:right]
    if (new.shape[0] >= bottom and new.shape[1] >= right
            and np.abs(new[top:bottom, left:right] - patch).mean()
            < _UNCHANGED):
        return SAME, (x, y)
    if patch.std() < _PLAIN:
        return LOST, None
    found = _search(new, patch)
    if found is None:
        return LOST, None
    row, column = found
    return MOVED, (column + (x - left), row + (y - top))


def _search(image, patch):
    """The top left (row, column) of the one place `patch` matches well in
    `image`, or None. Sum of squared differences at every placement, by
    Fourier transform for the cross term and an integral image for the rest.
    """
    height, width = image.shape
    rows, columns = patch.shape
    if rows > height or columns > width:
        return None
    image = image.astype(np.float64)
    patch = patch.astype(np.float64)
    spectrum = np.fft.rfft2(image)
    padded = np.zeros_like(image)
    padded[:rows, :columns] = patch
    cross = np.fft.irfft2(spectrum * np.conj(np.fft.rfft2(padded)),
                          s=image.shape)
    squares = np.pad(np.square(image), ((1, 0), (1, 0))).cumsum(0).cumsum(1)
    valid_rows, valid_columns = height - rows + 1, width - columns + 1
    window = (squares[rows:rows + valid_rows, columns:columns + valid_columns]
              - squares[:valid_rows, columns:columns + valid_columns]
              - squares[rows:rows + valid_rows, :valid_columns]
              + squares[:valid_rows, :valid_columns])
    error = (window - 2 * cross[:valid_rows, :valid_columns]
             + np.square(patch).sum())
    error = np.maximum(error, 0) / (patch.size * (patch.var() + 1.0))
    best = np.unravel_index(np.argmin(error), error.shape)
    if error[best] > _GOOD:
        return None
    # The next best place well away from the best, which must be clearly
    # worse, or the patch is in two places.
    rest = error.copy()
    rest[max(0, best[0] - rows // 2):best[0] + rows // 2 + 1,
         max(0, best[1] - columns // 2):best[1] + columns // 2 + 1] = np.inf
    if np.isfinite(rest).any() and rest.min() < max(_GOOD,
                                                    _CLEARER * error[best]):
        return None
    return int(best[0]), int(best[1])
