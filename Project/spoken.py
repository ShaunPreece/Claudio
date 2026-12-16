"""Counts, lists and dates worded for a screen reader."""


def ordinal(n):
    """'1st', '2nd', '11th', '23rd'."""
    if 11 <= n % 100 <= 13:
        return f"{n}th"
    return f"{n}{ {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th') }"


def spoken_date(when):
    """A date or datetime as '9th November 2026'. An all-digit date is read
    as numbers, or month first."""
    return f"{ordinal(when.day)} {when.strftime('%B')} {when.year}"


def count_of(n, one, many=None):
    """'1 file', '3 files'. `many` is the plural when adding an s is wrong."""
    return f"{n} {one if n == 1 else (many or one + 's')}"


def spoken_list(names):
    """"Hydra", "Hydra and Dial", "Hydra, Dial and Claudio"."""
    names = list(names)
    if len(names) < 2:
        return "".join(names)
    return ", ".join(names[:-1]) + " and " + names[-1]
