"""How long a turn has been running, as the status bar says it."""

import pytest


wx = pytest.importorskip("wx")

from ui import main_frame  # noqa: E402


def test_the_elapsed_figure_has_a_status_field_of_its_own():
    """Not folded into field 0: that is the state word, Ready or Working, and
    an elapsed figure overwriting it would lose the state."""
    assert main_frame._SB_STATUS != main_frame._SB_ELAPSED
    assert main_frame.ELAPSED_EVERY >= 30


@pytest.mark.parametrize("seconds,expected", [
    (0, ""), (29, ""), (30, "30 seconds"),
    (59, "30 seconds"), (60, "1 minute"), (90, "1 minute 30 seconds"),
    (120, "2 minutes"), (3600, "60 minutes"),
])
def test_the_elapsed_figure_reads_as_words_not_as_a_clock(seconds, expected):
    # Spoken by a screen reader, where "1:30" is read as a time of day.
    bucket = seconds // main_frame.ELAPSED_EVERY
    assert main_frame._elapsed_text(bucket) == expected
