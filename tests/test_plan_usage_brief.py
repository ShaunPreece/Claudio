"""The status bar's usage field: how much is left, in one field.

THREE FIGURES, ONE FIELD, and that is the design rather than a saving of
space. A screen reader reads every field of a status bar in turn, so a field
of its own for the context would be one more thing to listen past each time;
and the three answer one question, which is how much is left.

Context is read from the CLI with a control request at the end of each turn.
It is local bookkeeping, the same figure `/context` shows, so asking costs no
tokens and nothing against the plan.
"""

import plan_usage


def snapshot(**windows):
    """A Snapshot carrying the given windows, as fractions."""
    return plan_usage.Snapshot(
        "allowed", "five_hour",
        [(key, fraction, None) for key, fraction in windows.items()])


def test_the_context_comes_first_because_it_is_the_one_you_can_act_on():
    # Starting a new conversation empties the context; nothing the user does
    # moves the account's windows.
    said = plan_usage.brief(snapshot(five_hour=0.42, seven_day=0.18), 34)
    assert said == "Usage: context 34%, 5 hour 42%, week 18%"


def test_the_plan_windows_read_without_a_context_figure():
    said = plan_usage.brief(snapshot(five_hour=0.42, seven_day=0.18))
    assert said == "Usage: 5 hour 42%, week 18%"


def test_the_context_reads_before_any_reply_has_arrived():
    """There is a context before the first turn: the system prompt, the tools
    and the CLAUDE.md files. The plan windows only arrive with a reply, so
    this is the normal state of a fresh window."""
    assert plan_usage.brief(None, 12) == "Usage: context 12%"


def test_nothing_yet_says_so_rather_than_reading_as_empty():
    assert plan_usage.brief(None) == "Usage: after first reply"


def test_a_reply_that_reported_no_usable_window_is_not_still_waiting():
    # Waiting is worth saying; a figure that arrived and was unusable is not
    # going to improve by waiting for the next one.
    assert plan_usage.brief(snapshot()) == "Usage: not reported"


def test_a_window_with_no_figure_is_left_out_rather_than_read_as_zero():
    said = plan_usage.brief(snapshot(five_hour=None, seven_day=0.18))
    assert said == "Usage: week 18%"


def test_a_window_the_cli_adds_later_does_not_crowd_the_field():
    # Only the two main ones fit; Ctrl+U reads every window.
    said = plan_usage.brief(snapshot(five_hour=0.42, seven_day_opus=0.9), 5)
    assert said == "Usage: context 5%, 5 hour 42%"


def test_the_percentages_are_whole_numbers():
    # Spoken aloud, where "42.37 percent" is noise around one useful digit.
    assert plan_usage.brief(snapshot(five_hour=0.4237), 33.6) \
        == "Usage: context 34%, 5 hour 42%"
