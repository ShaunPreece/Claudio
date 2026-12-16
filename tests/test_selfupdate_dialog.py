"""The update dialog: three answers, Later on both Escape and Enter, the
release notes in a control the screen reader can arrow through, and then the
whole download inside the same dialog rather than a second one.

Built hidden: nothing is shown and focus does not move.
"""

import datetime

import pytest


wx = pytest.importorskip("wx")

pytestmark = pytest.mark.usefixtures("no_focus")

from helpers import heard_name, index_json, tab_stops  # noqa: E402
from selfupdate import indexfile, phrases  # noqa: E402
from selfupdate.versions import UpdateVersion  # noqa: E402
from ui.app_update_dialog import INSTALL, LATER, SKIP, AppUpdateDialog  # noqa: E402


@pytest.fixture
def installs():
    return []


@pytest.fixture
def dialog(app, installs):
    offer = indexfile.parse(index_json(notes="Fixed the thing you reported."))
    running = UpdateVersion.parse("1.28.0")
    dlg = AppUpdateDialog(
        None,
        phrases.confirm_title(offer.version),
        phrases.confirm_heading(offer.version),
        phrases.confirm_body(running, offer, datetime.date(2026, 10, 24)),
        lambda: installs.append("started"),
    )
    yield dlg
    dlg.Destroy()


@pytest.fixture
def installing(dialog):
    """The dialog in its download stage, Install pressed."""
    press(dialog, INSTALL)
    wx.GetApp().Yield(True)
    return dialog


def press(dialog, button_id):
    """Activate a button the way the keyboard does."""
    event = wx.CommandEvent(wx.EVT_BUTTON.typeId, button_id)
    event.SetEventObject(dialog.FindWindow(button_id))
    dialog.ProcessEvent(event)


def shown_button(dialog):
    """The one button the download stage is showing."""
    return next(child for child in dialog.panel.GetChildren()
                if isinstance(child, wx.Button) and child.IsShown())


def bar(dialog):
    """The download stage's progress bar."""
    return next(child for child in dialog.panel.GetChildren()
                if isinstance(child, wx.Gauge))


def test_all_three_answers_are_offered(dialog):
    for answer in (INSTALL, SKIP, LATER):
        assert dialog.FindWindow(answer) is not None


def test_a_hurried_enter_or_escape_changes_nothing(dialog):
    # Later, not Install, on both: pressing the key that dismisses a dialog
    # must never be the one that replaces the app.
    assert dialog.GetEscapeId() == LATER
    assert dialog.GetDefaultItem() is dialog.FindWindow(LATER)


def test_the_release_notes_are_in_the_body_rather_than_behind_a_link(dialog):
    # Them being read before the decision is the point of the whole feature.
    assert "Fixed the thing you reported." in dialog.text.GetValue()


def test_the_notes_are_readable_a_line_at_a_time(dialog):
    # A message box is read once with no way back to a line; a read-only text
    # box can be arrowed through, read with say-all and searched.
    assert dialog.text.IsMultiLine()
    assert heard_name(dialog.text) == "What changed:"


def test_the_title_asks_the_question_it_is_deciding(dialog):
    # The title is the dialog's accessible name, so it is what the screen
    # reader says on open.
    assert dialog.GetTitle() == "Install Claudio 1.29.0?"


def test_the_first_thing_read_is_which_version_this_is(dialog):
    # Focus starts at the top of the text, so the opening line is announced.
    assert dialog.text.GetValue().startswith("You are running Claudio 1.28.0.")


def test_the_heading_does_not_repeat_the_title(dialog):
    headings = [child.GetLabel() for child in dialog.GetChildren()[0]
                .GetChildren() if isinstance(child, wx.StaticText)]
    assert dialog.GetTitle() not in headings


# ---- the settings page ----------------------------------------------------

def test_the_start_up_switch_round_trips(build_settings):
    dialog = build_settings(update_at_start=True)
    assert dialog.update_at_start_check.GetValue()
    dialog.update_at_start_check.SetValue(False)
    dialog._on_save(wx.CommandEvent(wx.EVT_BUTTON.typeId, wx.ID_OK))
    assert dialog.update_at_start is False


def test_the_settings_page_says_where_things_stand(build_settings):
    dialog = build_settings(update_at_start=True,
                            update_last_checked=datetime.date(2026, 10, 10),
                            update_skipped="1.29.0")
    said = dialog._update_status()
    assert "each time it starts" in said and "1.29.0" in said
    assert phrases.WHERE in said and phrases.KEY in said


def test_the_status_follows_the_switch(build_settings):
    dialog = build_settings(update_at_start=True)
    dialog.update_at_start_check.SetValue(False)
    dialog.update_at_start_check.ProcessWindowEvent(
        wx.CommandEvent(wx.EVT_CHECKBOX.typeId,
                        dialog.update_at_start_check.GetId()))
    box = dialog._update_status_box
    text = (box.GetLabel() if isinstance(box, wx.StaticText)
            else box.GetValue())
    assert "only when you ask" in text.replace("\n", " ")


# ---- the whole update inside the one dialog -------------------------------

def test_install_does_not_close_the_dialog(dialog, installs):
    """One job gets one surface. A dialog followed by progress somewhere else
    is two arrivals to follow for one piece of work, and it hands the user
    back to an app that is about to close itself."""
    press(dialog, INSTALL)
    wx.GetApp().Yield(True)
    assert installs == ["started"]
    # The question and its buttons are replaced, not dismissed: the dialog
    # itself is still the thing in front of the user.
    assert dialog.FindWindow(INSTALL).IsShown() is False
    assert dialog.text.IsShown() is False


@pytest.mark.usefixtures("installing")
def test_the_progress_view_has_exactly_one_control_that_takes_focus(dialog):
    """Cancel, and nothing else: the stages are notifications, so the button
    names only what it does. A wx.Gauge is not a tab stop, which is why it
    can share the view."""
    shown = tab_stops(dialog)
    assert len(shown) == 1 and isinstance(shown[0], wx.Button)
    assert shown[0].GetLabel() == "Cancel"


@pytest.mark.usefixtures("installing")
def test_the_bar_is_native_so_every_screen_reader_reports_it(dialog):
    bars = [child for child in dialog.panel.GetChildren()
            if isinstance(child, wx.Gauge)]
    assert len(bars) == 1 and bars[0].IsShown()
    assert heard_name(bars[0]) == "Update progress:"


@pytest.mark.usefixtures("installing")
def test_each_stage_is_said_without_renaming_the_button(dialog, monkeypatch):
    """A line in a button's name is followed by "button", which reads as
    something to press. The stages go to the screen reader as notifications
    instead."""
    said = []
    monkeypatch.setattr(dialog._notifier, "say",
                        lambda text, *args: said.append(text))
    dialog.say(phrases.DOWNLOADING)
    dialog.say(phrases.CHECKING_STAGE)
    assert said == [phrases.DOWNLOADING, phrases.CHECKING_STAGE]
    button = shown_button(dialog)
    assert button.GetLabel() == "Cancel"


@pytest.mark.usefixtures("installing")
def test_the_bar_shows_the_fraction_and_pulses_when_there_is_none(dialog):
    dialog.progress(25, 100)
    assert bar(dialog).GetValue() == 25
    # No declared length. Pulsing is the only honest reading, and it must not
    # be mistaken for a download that has not started. wx.Gauge gives no way
    # to read a pulse back, so this checks only that the call is accepted.
    dialog.progress(5000, 0)


@pytest.mark.usefixtures("installing")
def test_the_bar_is_left_where_it_got_to_rather_than_going_indeterminate(
        dialog):
    """Switching to indeterminate once the bytes are in swallows the last
    reading, so the user hears 99 per cent and then nothing."""
    dialog.progress(100, 100)
    dialog.offer_close()
    assert bar(dialog).GetValue() == bar(dialog).GetRange()


@pytest.mark.usefixtures("installing")
def test_cancel_stops_the_download_rather_than_only_closing_the_dialog(
        dialog):
    assert dialog.cancelled is False
    button = shown_button(dialog)
    press(dialog, button.GetId())
    # The download reads this flag; without it the worker would run on
    # against a dialog that has gone.
    assert dialog.cancelled is True


@pytest.mark.usefixtures("installing")
def test_escape_during_the_download_is_the_same_as_cancel(dialog):
    button = shown_button(dialog)
    # Escape activates whichever button carries the escape id, so the two
    # cannot answer differently.
    assert dialog.GetEscapeId() == button.GetId()


@pytest.mark.usefixtures("installing")
def test_nothing_is_left_to_press_when_the_warning_is_said(dialog):
    """Anything under "Claudio will now close" reads as the step that does
    it, and Space pressed on it while waiting is a press nobody meant. The
    controls go before the warning is said."""
    dialog.nothing_left_to_do()
    assert tab_stops(dialog) == []
    assert not bar(dialog).IsShown()
    # Nothing is left to cancel, so closing the dialog now is not a cancel.
    dialog.Close()
    assert dialog.cancelled is False


@pytest.mark.usefixtures("installing")
def test_a_failure_turns_cancel_into_close(dialog):
    dialog.offer_close()
    button = shown_button(dialog)
    assert button.GetLabel() == "Close"
    # Pressed now, it only closes: there is no download left to stop.
    press(dialog, button.GetId())
    assert dialog.cancelled is False


@pytest.mark.usefixtures("installing")
def test_a_launch_that_fails_gets_its_control_back(dialog):
    """The one thing that can go wrong after the controls are taken away.
    Without this the dialog has no way out: it is no longer about to close
    itself."""
    dialog.nothing_left_to_do()

    dialog.offer_close()

    shown = tab_stops(dialog)
    assert len(shown) == 1 and shown[0].GetLabel() == "Close"
