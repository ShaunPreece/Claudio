"""The OK and Cancel row of a dialog whose controls sit on a panel."""

import wx


def ok_cancel_row(panel, ok_label=""):
    """The realised row, OK the default button, for the panel's sizer.

    The buttons are children of the PANEL, like everything else in its sizer.
    CreateStdDialogButtonSizer parents them on the dialog, which wx asserts on
    inside the dialog's constructor, and the dialog never opens."""
    buttons = wx.StdDialogButtonSizer()
    ok = wx.Button(panel, wx.ID_OK, ok_label)
    ok.SetDefault()
    buttons.AddButton(ok)
    buttons.AddButton(wx.Button(panel, wx.ID_CANCEL))
    buttons.Realize()
    return buttons
