"""Choosing one item: the list is named by its label and starts on the first
item, or on none for a step, and cancelling or going back chooses nothing."""

import re
from pathlib import Path

import pytest


wx = pytest.importorskip("wx")

from ui import choice_dialog  # noqa: E402


def test_the_first_item_is_selected_and_the_label_comes_first(app):
    dlg = choice_dialog.ChoiceDialog(None, "&Links:", "Links", ["a", "b"])
    try:
        assert dlg.selection == 0
        first, second = list(dlg.GetChildren())[:2]
        # The label straight before the list is what names it.
        assert isinstance(first, wx.StaticText) and second is dlg.list
    finally:
        dlg.Destroy()


def test_a_step_chooses_nothing_and_continues_only_after_a_choice(app):
    dlg = choice_dialog.ChoiceDialog(None, "Pick:", "Pick", ["a", "b"],
                                     step=True)
    try:
        go_on = dlg.FindWindow(wx.ID_OK)
        assert go_on.GetLabel() == "&Continue"
        # Back is wx.ID_CANCEL, so Escape and the title bar's close press it.
        assert dlg.FindWindow(wx.ID_CANCEL).GetLabel() == "&Back"
        assert dlg.selection == wx.NOT_FOUND
        assert not go_on.IsEnabled()
        dlg.list.SetSelection(1)
        dlg.list.ProcessEvent(
            wx.CommandEvent(wx.wxEVT_LISTBOX, dlg.list.GetId()))
        assert go_on.IsEnabled()
    finally:
        dlg.Destroy()


def test_no_dialog_uses_wxs_button_row():
    """wx's row focuses OK as it is made, so the dialog opens there and its
    question goes unread. `ui.dialog_buttons.ok_cancel_row` does not."""
    project = Path(choice_dialog.__file__).parents[1]
    using = [path.name for path in project.rglob("*.py")
             if re.search(r"\.Create(StdDialog|Separated)?Button(Sizer)?\w*\(",
                          path.read_text(encoding="utf-8"))]
    assert using == []


@pytest.mark.parametrize("answer, chosen", [(wx.ID_OK, 1),
                                            (wx.ID_CANCEL, None)])
def test_choose_gives_the_index_or_none(app, monkeypatch, answer, chosen):
    def show(self):
        self.list.SetSelection(1)
        return answer

    monkeypatch.setattr(choice_dialog.ChoiceDialog, "ShowModal", show)
    assert choice_dialog.choose(None, "Pick:", "Pick", ["a", "b"]) == chosen
