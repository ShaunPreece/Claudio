"""The one modal every long message in the app is shown in.

WHAT IT IS READ FROM. A dialog activating gives keyboard focus to its first
tab stop, and that event is what a screen reader reads the body out from. Two
things keep it true, and both are easy to undo by accident: the text box has
to be the first focusable control, and nothing may focus it from the
constructor as well. Focused twice, the box raises two focus events back to
back, the second a plain focus on a multi-line edit, which reads the caret
line rather than the block: the release notes are read twice, the second
time as half a sentence.

Built hidden: nothing is shown and focus does not move.
"""

import inspect

import pytest


wx = pytest.importorskip("wx")

pytestmark = pytest.mark.usefixtures("no_focus")

from helpers import tab_stops  # noqa: E402
from ui.text_dialog import TextDialog  # noqa: E402


@pytest.fixture
def dialog(app):
    dlg = TextDialog(None, "A title", "A heading", "&The label:",
                     "The first line.\n\nAnd the rest of it.", (500, 400))
    yield dlg
    dlg.Destroy()


def test_the_text_is_the_first_thing_focus_can_land_on(dialog):
    assert tab_stops(dialog)[0] is dialog.text


def test_the_text_is_not_focused_before_the_dialog_is_shown():
    """A source test, because only a running screen reader can hear the
    fault. Focusing the box here as well as letting the dialog do it on
    activation reads the body out twice."""
    assert "SetFocus" not in inspect.getsource(TextDialog.__init__)


def test_the_reading_starts_at_the_first_line(dialog):
    assert dialog.text.GetInsertionPoint() == 0


def test_one_button_answers_both_enter_and_escape(dialog):
    assert dialog.GetDefaultItem() is dialog.FindWindow(wx.ID_OK)
    assert dialog.GetEscapeId() == wx.ID_OK


def _press_while_modal(dialog, button_id, monkeypatch):
    """Press a button as if the dialog were shown modally, and return what
    it ended the modal with. A hidden dialog is never modal, so `IsModal`
    and `EndModal` are stood in for."""
    ended = []
    monkeypatch.setattr(dialog, "IsModal", lambda: True)
    monkeypatch.setattr(dialog, "EndModal", ended.append)
    event = wx.CommandEvent(wx.EVT_BUTTON.typeId, button_id)
    event.SetEventObject(dialog.FindWindow(button_id))
    dialog.ProcessEvent(event)
    return ended


SKIP_LIKE = wx.ID_NO


@pytest.fixture
def three_buttons(app):
    dlg = TextDialog(None, "A title", "A heading", "&The label:", "Text.",
                     (500, 400),
                     buttons=((wx.ID_OK, "&Yes"), (SKIP_LIKE, "&Skip"),
                              (wx.ID_CANCEL, "&Later")))
    yield dlg
    dlg.Destroy()


def test_a_button_wx_does_not_close_for_ends_the_dialog_with_its_id(
        three_buttons, monkeypatch):
    """wx closes a dialog by itself only for OK, Cancel and the escape id, so
    any other button, such as Skip this version, does nothing unless it is
    bound."""
    assert _press_while_modal(three_buttons, SKIP_LIKE, monkeypatch) == [
        SKIP_LIKE]


def test_wx_own_buttons_are_left_to_wx(three_buttons, monkeypatch):
    for button_id in (wx.ID_OK, wx.ID_CANCEL):
        assert _press_while_modal(three_buttons, button_id,
                                  monkeypatch) == []


def test_a_subclass_handler_for_its_own_button_still_wins(app, monkeypatch):
    """A button that keeps its dialog open, as the update dialog's Install
    does while the download runs. The catch-all must not end the dialog
    first."""
    own = wx.NewIdRef()

    class KeepsOpen(TextDialog):
        def __init__(self):
            super().__init__(None, "A title", "A heading", "&Text:",
                             "Text.", (500, 400),
                             buttons=((own, "&Start"), (wx.ID_CANCEL,
                                                        "&Cancel")))
            self.started = []
            self.Bind(wx.EVT_BUTTON, lambda _event: self.started.append(1),
                      id=own)

    dlg = KeepsOpen()
    try:
        assert _press_while_modal(dlg, own, monkeypatch) == []
        assert dlg.started == [1]
    finally:
        dlg.Destroy()
