"""Choosing one item: the list is named by its label, starts on the first
item, and nothing is chosen when the dialog is cancelled."""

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


@pytest.mark.parametrize("answer, chosen", [(wx.ID_OK, 1),
                                            (wx.ID_CANCEL, None)])
def test_choose_gives_the_index_or_none(app, monkeypatch, answer, chosen):
    def show(self):
        self.list.SetSelection(1)
        return answer

    monkeypatch.setattr(choice_dialog.ChoiceDialog, "ShowModal", show)
    assert choice_dialog.choose(None, "Pick:", "Pick", ["a", "b"]) == chosen
