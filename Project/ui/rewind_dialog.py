"""Rewind (Ctrl+Shift+Z). `RewindDialog` lists the user's messages, newest
first, to choose how far back to go. Choosing one asks the CLI for a file dry
run, and `RewindConfirmDialog` says what would change and what to put back:
the conversation, Claude's file changes, or both.

The list is the first tab stop and nothing here calls SetFocus: Windows
focuses it as the dialog activates (see ui/text_dialog.py).
"""

import wx

import rewind
from ui.dark_mode import ThemedDialog
from ui.lists import ListBox
from ui.text_dialog import TextDialog


_ACTIONS = {
    rewind.BOTH: wx.NewIdRef(),
    rewind.CONVERSATION: wx.NewIdRef(),
    rewind.FILES: wx.NewIdRef(),
}


class RewindDialog(ThemedDialog):
    def __init__(self, parent, points):
        """`points`: (uuid, text) pairs, newest first. After ShowModal returns
        wx.ID_OK, `chosen` is the (uuid, text) picked."""
        super().__init__(parent, title="Rewind",
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self._points = list(points)
        self.chosen = None

        panel = wx.Panel(self)
        outer = wx.BoxSizer(wx.VERTICAL)
        outer.Add(wx.StaticText(
            panel, label="Go back to before your &message:"),
            0, wx.LEFT | wx.RIGHT | wx.TOP, 10)
        self.list = ListBox(panel, choices=[rewind.row(t) for _u, t in self._points])
        if self._points:
            self.list.SetSelection(0)
        outer.Add(self.list, 1, wx.EXPAND | wx.ALL, 10)

        row = wx.BoxSizer(wx.HORIZONTAL)
        row.AddStretchSpacer()
        go = wx.Button(panel, wx.ID_OK, "C&ontinue")
        go.SetDefault()
        row.Add(go, 0, wx.ALL, 5)
        row.Add(wx.Button(panel, wx.ID_CANCEL, "&Cancel"), 0, wx.ALL, 5)
        outer.Add(row, 0, wx.EXPAND)

        panel.SetSizer(outer)
        self.SetInitialSize(self.FromDIP(wx.Size(620, 420)))
        self.CentreOnParent()

        self.list.Bind(wx.EVT_LISTBOX_DCLICK, lambda _e: self._choose())
        go.Bind(wx.EVT_BUTTON, lambda _e: self._choose())

    def _choose(self):
        index = self.list.GetSelection()
        if 0 <= index < len(self._points):
            self.chosen = self._points[index]
            self.EndModal(wx.ID_OK)


class RewindConfirmDialog(TextDialog):
    """What a rewind would change, with a button for each thing it can put
    back. After ShowModal, `action` is a `rewind` action or None.

    Cancel comes first, which makes it the default: Enter in the text box
    must never change anything."""

    def __init__(self, parent, body, files):
        """`files`: there are file changes to undo, so the file choices are
        offered."""
        if files:
            buttons = ((wx.ID_CANCEL, "&Cancel"),
                       (_ACTIONS[rewind.BOTH], "Rewind conversation &and files"),
                       (_ACTIONS[rewind.CONVERSATION], "Rewind conversation &only"),
                       (_ACTIONS[rewind.FILES], "Undo &file changes only"))
        else:
            buttons = ((wx.ID_CANCEL, "&Cancel"),
                       (_ACTIONS[rewind.CONVERSATION], "&Rewind the conversation"))
        super().__init__(parent, "Rewind", "Check what will change before you "
                         "choose.", "&Details:", body, (640, 480),
                         buttons=buttons)
        self.action = None
        for action, button_id in _ACTIONS.items():
            self.Bind(wx.EVT_BUTTON, lambda _e, a=action: self._choose(a),
                      id=button_id)

    def _choose(self, action):
        self.action = action
        self.EndModal(wx.ID_OK)
