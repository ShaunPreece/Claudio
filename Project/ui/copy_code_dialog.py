"""The Copy code picker (Ctrl+Shift+Y). Lists every piece of code in the message
being read, or else in Claude's latest reply that has any, so a command can
reach the clipboard without having to select it character by character in the
conversation.

In the conversation, Enter or Ctrl+C copies the code at the caret, which
means finding that code first. This list is one keystroke away and names
every candidate before anything is copied. The preview below it is
read-only and reachable on its own, so the text can be read line by line first.
"""

import wx

from spoken import count_of
from ui.dark_mode import ThemedDialog
from ui.lists import ListBox


def describe(item):
    """One line naming a code item for the list: what it is, how big, and enough
    of the text to tell two candidates apart when they are read aloud."""
    text = item.get("text", "")
    lines = text.split("\n")
    first = next((ln.strip() for ln in lines if ln.strip()), "")
    if len(first) > 70:
        first = first[:70] + "..."
    if item.get("block"):
        return f"Code block, {count_of(len(lines), 'line')}: {first}"
    return f"Command: {first}"


class CopyCodeDialog(ThemedDialog):
    def __init__(self, parent, items, here=False):
        """`here`: the items are from the message at the transcript's caret
        rather than the latest reply with any."""
        super().__init__(
            parent,
            title="Copy code",
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )

        self._items = list(items)
        # Public result, read by the caller after ShowModal == wx.ID_OK.
        self.selected_text = ""

        panel = wx.Panel(self)
        outer = wx.BoxSizer(wx.VERTICAL)

        heading = wx.StaticText(
            panel, label="Code in this message:" if here else "Code in the latest reply:"
        )
        outer.Add(heading, 0, wx.ALL, 10)

        list_label = wx.StaticText(panel, label="Code &items:")
        outer.Add(list_label, 0, wx.LEFT | wx.RIGHT, 10)
        self.list = ListBox(panel, choices=[describe(i) for i in self._items])
        if self._items:
            self.list.SetSelection(0)
        outer.Add(self.list, 1, wx.EXPAND | wx.ALL, 10)

        preview_label = wx.StaticText(panel, label="&Preview:")
        outer.Add(preview_label, 0, wx.LEFT | wx.RIGHT, 10)
        self.preview = wx.TextCtrl(
            panel, style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_DONTWRAP
        )
        outer.Add(self.preview, 1, wx.EXPAND | wx.ALL, 10)

        btn_row = wx.BoxSizer(wx.HORIZONTAL)
        copy_btn = wx.Button(panel, wx.ID_OK, "C&opy")
        copy_btn.SetDefault()
        cancel_btn = wx.Button(panel, wx.ID_CANCEL, "&Cancel")
        btn_row.AddStretchSpacer()
        btn_row.Add(copy_btn, 0, wx.ALL, 5)
        btn_row.Add(cancel_btn, 0, wx.ALL, 5)
        outer.Add(btn_row, 0, wx.EXPAND)

        panel.SetSizer(outer)
        self.SetInitialSize(self.FromDIP(wx.Size(620, 520)))
        self.CentreOnParent()

        self.list.Bind(wx.EVT_LISTBOX, self._on_select)
        # Double-click (or Enter on the list, which wx maps to the same event)
        # copies straight away, matching how a file picker behaves.
        self.list.Bind(wx.EVT_LISTBOX_DCLICK, self._on_activate)
        self.Bind(wx.EVT_BUTTON, self._on_copy, id=wx.ID_OK)

        self._sync_preview()

    def _current(self):
        idx = self.list.GetSelection()
        if 0 <= idx < len(self._items):
            return self._items[idx]
        return None

    def _sync_preview(self):
        item = self._current()
        self.preview.SetValue(item.get("text", "") if item else "")
        self.preview.SetInsertionPoint(0)

    def _on_select(self, _event):
        self._sync_preview()

    def _on_activate(self, _event):
        self._on_copy(None)
        self.EndModal(wx.ID_OK)

    def _on_copy(self, event):
        item = self._current()
        self.selected_text = item.get("text", "") if item else ""
        if event is not None:
            event.Skip()  # let the dialog close with wx.ID_OK
