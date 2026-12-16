"""A modal dialog listing previous conversations for the current folder, so the
user can pick one to resume.

Accessibility: a native wx.ListBox (arrow keys to move, screen reader announces
each item), each item a plain line with the date and a short summary. Enter or
the Resume button confirms; Escape cancels. Double-clicking an item also
confirms. Focus starts in the list.
"""

import wx

from history import format_session_label
from ui.dark_mode import ThemedDialog
from ui.lists import ListBox


class SessionDialog(ThemedDialog):
    def __init__(self, parent, sessions):
        super().__init__(
            parent,
            title="Resume a conversation",
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )
        self.sessions = sessions

        panel = wx.Panel(self)
        v = wx.BoxSizer(wx.VERTICAL)

        label = wx.StaticText(
            panel, label="&Choose a conversation to resume (newest first):"
        )
        v.Add(label, 0, wx.ALL, 10)

        self.listbox = ListBox(panel, style=wx.LB_SINGLE | wx.LB_NEEDED_SB)
        for info in sessions:
            self.listbox.Append(format_session_label(info))
        if sessions:
            self.listbox.SetSelection(0)
        self.listbox.Bind(wx.EVT_LISTBOX_DCLICK, self._on_dclick)
        v.Add(self.listbox, 1, wx.EXPAND | wx.ALL, 10)

        btns = wx.BoxSizer(wx.HORIZONTAL)
        resume = wx.Button(panel, wx.ID_OK, "&Resume")
        cancel = wx.Button(panel, wx.ID_CANCEL, "&Cancel")
        resume.SetDefault()
        btns.AddStretchSpacer()
        btns.Add(resume, 0, wx.ALL, 5)
        btns.Add(cancel, 0, wx.ALL, 5)
        v.Add(btns, 0, wx.EXPAND)

        panel.SetSizer(v)
        self.SetInitialSize(self.FromDIP(wx.Size(680, 460)))
        self.CentreOnParent()

    def _on_dclick(self, _event):
        self.EndModal(wx.ID_OK)

    def get_selected(self):
        index = self.listbox.GetSelection()
        if index == wx.NOT_FOUND:
            return None
        return self.sessions[index]
