"""Choosing one item from a list, in place of wx.SingleChoiceDialog.

wx's own dialog is not a `ThemedDialog`, so its list is never named after
its label, it ignores the theme, and on a Mac it opens with the keyboard on
nowhere in particular. This one is: the message names the list, the list is
where the dialog opens, and Enter on an item chooses it.
"""

import wx

from ui.dark_mode import ThemedDialog
from ui.lists import ListBox


class ChoiceDialog(ThemedDialog):
    """Ends wx.ID_OK with `selection` the chosen item's index, wx.ID_CANCEL
    for Cancel or Escape."""

    def __init__(self, parent, message, title, choices):
        super().__init__(parent, title=title)
        sizer = wx.BoxSizer(wx.VERTICAL)
        # The label straight before the list, which it names.
        sizer.Add(wx.StaticText(self, label=message), 0,
                  wx.LEFT | wx.RIGHT | wx.TOP, 12)
        self.list = ListBox(self, choices=list(choices))
        if choices:
            self.list.SetSelection(0)
        self.list.SetMinSize(self.FromDIP(wx.Size(420, 160)))
        self.list.Bind(wx.EVT_LISTBOX_DCLICK,
                       lambda _event: self.EndModal(wx.ID_OK))
        sizer.Add(self.list, 1, wx.EXPAND | wx.ALL, 12)
        buttons = self.CreateStdDialogButtonSizer(wx.OK | wx.CANCEL)
        sizer.Add(buttons, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)
        self.SetSizerAndFit(sizer)
        self.CentreOnParent()

    @property
    def selection(self):
        return self.list.GetSelection()


def choose(parent, message, title, choices):
    """The index of the item chosen, or None."""
    dlg = ChoiceDialog(parent, message, title, choices)
    try:
        if dlg.ShowModal() != wx.ID_OK or dlg.selection == wx.NOT_FOUND:
            return None
        return dlg.selection
    finally:
        dlg.Destroy()
