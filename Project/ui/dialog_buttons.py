"""The OK and Cancel row of a dialog, whether or not its controls sit on a
panel."""

import wx


def ok_cancel_row(panel, ok_label="", cancel_label=""):
    """The realised row, OK the default button, for `panel`'s sizer. `panel`
    is the dialog itself when it has no panel.

    The buttons are children of the PANEL, like everything else in its sizer.
    CreateStdDialogButtonSizer parents them on the dialog, which wx asserts on
    inside the dialog's constructor, and the dialog never opens. It also moves
    the focus to OK, so a dialog with no panel opens there instead of on its
    first control, and a screen reader reads "OK" for the question."""
    buttons = wx.StdDialogButtonSizer()
    ok = wx.Button(panel, wx.ID_OK, ok_label)
    ok.SetDefault()
    buttons.AddButton(ok)
    buttons.AddButton(wx.Button(panel, wx.ID_CANCEL, cancel_label))
    buttons.Realize()
    return buttons
