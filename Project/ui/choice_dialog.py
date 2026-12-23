"""Choosing one item from a list, in place of wx.SingleChoiceDialog.

wx's own dialog is not a `ThemedDialog`, so its list is never named after
its label, it ignores the theme, and on a Mac it opens with the keyboard on
nowhere in particular. This one is: the message names the list, the list is
where the dialog opens, and Enter on an item chooses it.
"""

import wx

from ui.dark_mode import ThemedDialog
from ui.dialog_buttons import ok_cancel_row
from ui.lists import ListBox


class ChoiceDialog(ThemedDialog):
    """Ends wx.ID_OK with `selection` the chosen item's index, wx.ID_CANCEL
    for Cancel or Escape. `step`: the question is a step of the dialog it
    opens over, so its buttons are Back and Continue, nothing is chosen as it
    opens, and Continue is off until something is."""

    def __init__(self, parent, message, title, choices, step=False):
        super().__init__(parent, title=title)
        sizer = wx.BoxSizer(wx.VERTICAL)
        # The label straight before the list, which it names.
        label = wx.StaticText(self, label=message)
        label.Wrap(self.FromDIP(420))
        sizer.Add(label, 0, wx.LEFT | wx.RIGHT | wx.TOP, 12)
        self.list = ListBox(self, choices=list(choices))
        self.list.SetMinSize(self.FromDIP(wx.Size(420, 160)))
        self.list.Bind(wx.EVT_LISTBOX_DCLICK,
                       lambda _event: self.EndModal(wx.ID_OK))
        sizer.Add(self.list, 1, wx.EXPAND | wx.ALL, 12)
        sizer.Add(ok_cancel_row(self, "&Continue", "&Back") if step
                  else ok_cancel_row(self), 0,
                  wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)
        if step:
            go_on = self.FindWindow(wx.ID_OK)
            go_on.Disable()
            self.list.Bind(wx.EVT_LISTBOX, lambda _event: go_on.Enable())
        elif choices:
            self.list.SetSelection(0)
        self.SetSizerAndFit(sizer)
        self.CentreOnParent()

    @property
    def selection(self):
        return self.list.GetSelection()


def choose(parent, message, title, choices, step=False):
    """The index of the item chosen, or None. `step` as for the dialog."""
    dlg = ChoiceDialog(parent, message, title, choices, step)
    try:
        if dlg.ShowModal() != wx.ID_OK or dlg.selection == wx.NOT_FOUND:
            return None
        return dlg.selection
    finally:
        dlg.Destroy()
