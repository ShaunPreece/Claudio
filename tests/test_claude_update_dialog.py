"""Claude Code's update window: opened on the check, then the answer with
Install and Cancel or Close, then the update with no way out until it ends.
And the installation report, a window of its own.

Built hidden: nothing is shown and focus does not move.
"""

import pytest


wx = pytest.importorskip("wx")

pytestmark = pytest.mark.usefixtures("no_focus")

from helpers import heard_name, tab_stops  # noqa: E402
from ui.claude_report_dialog import (  # noqa: E402
    PENDING,
    TITLE,
    ClaudeReportDialog,
)
from ui.claude_update_dialog import (  # noqa: E402
    CHECKING_TITLE,
    CLOSE,
    DETAILS,
    INSTALL,
    STOP,
    WAIT,
    ClaudeUpdateDialog,
)


@pytest.fixture
def pressed():
    return []


@pytest.fixture
def build(app, pressed):
    made = []

    def make():
        dialog = ClaudeUpdateDialog(
            None, lambda: pressed.append("install"),
            lambda: pressed.append("details"),
            lambda: pressed.append("wait"))
        made.append(dialog)
        return dialog

    yield make
    for dialog in made:
        dialog.Destroy()


def press(dialog, button_id):
    event = wx.CommandEvent(wx.EVT_BUTTON.typeId, button_id)
    event.SetEventObject(dialog.FindWindow(button_id))
    dialog.ProcessEvent(event)


def shown(dialog, button_id):
    return dialog.FindWindow(button_id).IsShown()


def label(dialog, button_id):
    return dialog.FindWindow(button_id).GetLabel()


def offered(dialog, details=False):
    dialog.offer("Claude Code 2.1.300 is available",
                 "Claude Code 2.1.300 is available. You have 2.1.275.",
                 "&Install", details=details)
    return dialog


def test_it_opens_on_the_check_with_only_cancel(build):
    dialog = build()
    assert dialog.GetTitle() == CHECKING_TITLE
    assert tab_stops(dialog) == [dialog.FindWindow(STOP)]
    assert label(dialog, STOP) == "Cancel"
    assert dialog.GetEscapeId() == STOP


def test_the_text_sits_straight_on_the_dialog(build):
    """JAWS reads a dialog's text as it opens only for direct children."""
    dialog = build()
    assert dialog.heading.GetParent() is dialog
    assert all(child.GetParent() is dialog for child in tab_stops(dialog))


def test_an_offer_is_install_and_cancel_with_enter_on_cancel(build):
    dialog = offered(build())
    assert dialog.GetTitle() == "Claude Code 2.1.300 is available"
    assert [b.GetId() for b in tab_stops(dialog)] == [INSTALL, CLOSE]
    assert label(dialog, CLOSE) == "Cancel"
    assert dialog.GetDefaultItem() is dialog.FindWindow(CLOSE)
    assert dialog.GetEscapeId() == CLOSE


def test_an_answer_with_nothing_to_install_is_close(build):
    dialog = build()
    dialog.answer("Claude Code is up to date",
                  "Claude Code is up to date, version 2.1.300.")
    assert [b.GetId() for b in tab_stops(dialog)] == [CLOSE]
    assert label(dialog, CLOSE) == "&Close"
    assert dialog.heading.GetLabel().startswith("Claude Code is up to date")


def test_details_is_offered_only_when_asked(build, pressed):
    assert not shown(offered(build()), DETAILS)
    dialog = offered(build(), details=True)
    assert shown(dialog, DETAILS)
    press(dialog, DETAILS)
    assert pressed == ["details"]


def test_install_runs_inside_the_window(build, pressed):
    dialog = offered(build())
    press(dialog, INSTALL)
    wx.GetApp().Yield(True)
    assert pressed == ["install"]
    dialog.start_running("Getting ready to update Claude Code.")
    # Please wait is the one button, and no way out while Claude may be
    # stopped.
    assert [b.GetId() for b in tab_stops(dialog)] == [WAIT]
    assert label(dialog, WAIT) == "Please wait"
    assert dialog.GetEscapeId() == wx.ID_NONE
    close = wx.CloseEvent(wx.EVT_CLOSE.typeId)
    close.SetCanVeto(True)
    dialog.ProcessEvent(close)
    assert close.GetVeto()


def test_please_wait_says_how_long_rather_than_closing(build, pressed,
                                                       monkeypatch):
    dialog = offered(build())
    dialog.start_running("Installing.")
    ended = []
    monkeypatch.setattr(dialog, "EndModal", ended.append)
    press(dialog, WAIT)
    assert pressed == ["wait"] and ended == []


def test_the_outcome_replaces_the_text_and_close_comes_back(build):
    dialog = offered(build())
    dialog.start_running("Installing.")
    dialog.finish("Claude Code update failed", "The update did not complete.",
                  details=True)
    assert dialog.GetTitle() == "Claude Code update failed"
    assert [b.GetId() for b in tab_stops(dialog)] == [DETAILS, CLOSE]
    assert dialog.GetEscapeId() == CLOSE
    assert not dialog.running


def test_turning_it_down_later_puts_the_offer_back(build):
    dialog = offered(build())
    dialog.start_running("Getting ready.")
    dialog.back_to_offer()
    assert dialog.GetTitle() == "Claude Code 2.1.300 is available"
    assert [b.GetId() for b in tab_stops(dialog)] == [INSTALL, CLOSE]
    assert not dialog.running


def test_each_stage_lands_on_a_button_of_its_own(build):
    """A screen reader announces a button only when focus moves to it, not
    when the focused button is relabelled."""
    dialog = build()
    stages = [tab_stops(dialog)[-1]]
    offered(dialog)
    stages.append(tab_stops(dialog)[-1])
    dialog.start_running("Installing.")
    stages.append(tab_stops(dialog)[-1])
    dialog.finish("Claude Code updated", "Updated.")
    stages.append(tab_stops(dialog)[-1])
    assert [b.GetId() for b in stages] == [STOP, CLOSE, WAIT, CLOSE]
    assert dialog.GetDefaultItem() is dialog.FindWindow(CLOSE)


@pytest.fixture
def report(app):
    dialog = ClaudeReportDialog(None)
    yield dialog
    dialog.Destroy()


def test_the_report_is_a_window_of_its_own_to_read(report):
    assert report.GetTitle() == TITLE
    assert report.text.GetValue() == PENDING
    assert heard_name(report.text) == "Report:"
    assert tab_stops(report)[0] is report.text


def test_the_report_arriving_keeps_the_caret_where_it_was(report):
    report.set_report("Line one.\nLine two.\nLine three.")
    assert report.text.GetValue().startswith("Line one.")
    report.text.SetInsertionPoint(12)
    report.set_report("Line one.\nLine two.\nLine three, longer now.")
    assert report.text.GetInsertionPoint() == 12
