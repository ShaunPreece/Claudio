"""Asks what to find in the conversation, for the native transcript's Find.

The last search is kept and opens selected, as Notepad's Find does: typing
replaces it, Enter searches for it again, and End or an arrow keeps it to edit.
"""

import wx

from ui.dark_mode import ThemedDialog
from ui.dialog_buttons import ok_cancel_row
from ui.window_chrome import focus_opening_field


class FindDialog(ThemedDialog):
    """Calls `on_find(text)` when Find is pressed, BEFORE the dialog closes,
    so the caller can move the caret while focus is still here."""

    def __init__(self, parent, text, on_find):
        super().__init__(parent, title="Find", style=wx.DEFAULT_DIALOG_STYLE)
        self._on_find = on_find

        panel = wx.Panel(self)
        outer = wx.BoxSizer(wx.VERTICAL)
        # The static text immediately before an edit box is its name.
        outer.Add(wx.StaticText(panel, label="Find in the conversation:"),
                  0, wx.LEFT | wx.RIGHT | wx.TOP, 10)
        self.entry = wx.TextCtrl(panel, value=text)
        self.entry.SetMinSize(wx.Size(self.FromDIP(360), -1))
        outer.Add(self.entry, 0, wx.EXPAND | wx.ALL, 10)

        buttons = ok_cancel_row(panel, "&Find")
        outer.Add(buttons, 0, wx.ALIGN_RIGHT | wx.LEFT | wx.RIGHT | wx.BOTTOM, 10)

        panel.SetSizer(outer)
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(panel, 1, wx.EXPAND)
        self.SetSizerAndFit(sizer)
        self.Bind(wx.EVT_BUTTON, self._on_ok, id=wx.ID_OK)
        # Once the dialog is up. Focusing an edit box does not select it.
        wx.CallAfter(self._ready)

    def _ready(self):
        focus_opening_field(self.entry)
        self.entry.SelectAll()

    def _on_ok(self, event):
        text = self.entry.GetValue()
        if text:
            self._on_find(text)
        event.Skip()
