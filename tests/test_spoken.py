"""Numbers in the form a screen reader reads as words."""

from datetime import datetime
from types import SimpleNamespace

from history import format_session_label
from spoken import count_of, ordinal, spoken_date


def test_ordinals():
    assert [ordinal(n) for n in (1, 2, 3, 4, 11, 12, 13, 21, 22, 23, 111)] == [
        "1st", "2nd", "3rd", "4th", "11th", "12th", "13th", "21st", "22nd",
        "23rd", "111th"]


def test_a_date_reads_day_month_year():
    assert spoken_date(datetime(2026, 11, 9)) == "9th November 2026"


def test_the_resume_list_reads_its_dates_as_words():
    stamp = datetime(2026, 11, 9, 14, 30).timestamp() * 1000
    info = SimpleNamespace(last_modified=stamp, custom_title="Fix the build",
                           summary=None, first_prompt=None)
    assert format_session_label(info) == "9th November 2026, 14:30  -  Fix the build"


def test_counts():
    assert count_of(1, "file") == "1 file"
    assert count_of(0, "file") == "0 files"
    assert count_of(2, "match", "matches") == "2 matches"
