"""The Background tasks dialog (Ctrl+Shift+T): every command, monitor and
subagent this conversation has had in the background, with what it is doing
now, and buttons to read a task's output or stop it.

The list is the first tab stop and nothing here calls SetFocus: Windows
focuses it as the dialog activates, and a second focus from the constructor
reads the selected row twice (see ui/text_dialog.py).

The rows are rewritten while the dialog is open, as tasks end. Only a row
whose text changed is rewritten, since renaming the focused row is read aloud.
"""

import wx

from ui.dark_mode import ThemedDialog
from ui.lists import ListBox


class TasksDialog(ThemedDialog):
    def __init__(self, parent, board, on_output, on_stop):
        """`board`: the conversation's tasks.TaskBoard. `on_output(task_id)`
        and `on_stop(task_id)` are the frame's, and answer later."""
        super().__init__(parent, title="Background tasks",
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self._board = board
        self._on_output = on_output
        self._on_stop = on_stop
        self._ids = []

        panel = wx.Panel(self)
        outer = wx.BoxSizer(wx.VERTICAL)

        outer.Add(wx.StaticText(panel, label="&Tasks:"), 0,
                  wx.LEFT | wx.RIGHT | wx.TOP, 10)
        self.list = ListBox(panel)
        outer.Add(self.list, 1, wx.EXPAND | wx.ALL, 10)

        row = wx.BoxSizer(wx.HORIZONTAL)
        row.AddStretchSpacer()
        self.output_button = wx.Button(panel, label="View &output")
        self.stop_button = wx.Button(panel, label="&Stop task")
        close = wx.Button(panel, wx.ID_CANCEL, "&Close")
        for button in (self.output_button, self.stop_button, close):
            row.Add(button, 0, wx.ALL, 5)
        outer.Add(row, 0, wx.EXPAND)
        # Enter on the list reads the output, the thing most often wanted.
        self.output_button.SetDefault()

        panel.SetSizer(outer)
        self.SetInitialSize(self.FromDIP(wx.Size(620, 420)))
        self.CentreOnParent()

        self.list.Bind(wx.EVT_LISTBOX, lambda _e: self._sync_buttons())
        self.output_button.Bind(wx.EVT_BUTTON, self._on_output_button)
        self.stop_button.Bind(wx.EVT_BUTTON, self._on_stop_button)

        self.refresh()
        if self._ids:
            self.list.SetSelection(0)
        self._sync_buttons()

    def selected(self):
        index = self.list.GetSelection()
        if 0 <= index < len(self._ids):
            return self._board.get(self._ids[index])
        return None

    def refresh(self):
        """Redraw the rows from the board, keeping the selected task selected
        wherever it now sits."""
        current = self.selected()
        tasks = self._board.background()
        rows = [self._board.describe(t) for t in tasks]
        ids = [t.id for t in tasks]
        if ids == self._ids:
            for index, text in enumerate(rows):
                if self.list.GetString(index) != text:
                    self.list.SetString(index, text)
        else:
            self.list.Set(rows)
            self._ids = ids
            if current is not None and current.id in ids:
                self.list.SetSelection(ids.index(current.id))
            elif ids:
                self.list.SetSelection(0)
        self._sync_buttons()

    def _sync_buttons(self):
        task = self.selected()
        focus = wx.Window.FindFocus()
        self.output_button.Enable(bool(task and task.has_output))
        self.stop_button.Enable(bool(task and task.running))
        # A disabled button cannot hold focus, and Windows leaves it on
        # nothing at all.
        if focus in (self.output_button, self.stop_button) and not focus.IsEnabled():
            self.list.SetFocus()

    def _on_output_button(self, _event):
        task = self.selected()
        if task and task.has_output:
            self._on_output(task.id)

    def _on_stop_button(self, _event):
        task = self.selected()
        if task and task.running:
            self._on_stop(task.id)
