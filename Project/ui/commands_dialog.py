"""Commands (Ctrl+Shift+H, or /help typed in the message box): every slash
command this conversation can use, searchable, with what each one does. Use
puts the chosen command in the message box, or opens the menu item Claudio
does it with (slash_commands).

Focus lands on the search box. Typing in it narrows the list, which is
re-filled while the focus is elsewhere, so nothing is read twice; the count
and the first match are said once the typing pauses. Enter uses the selected
command, which after a search is the best match, and Down arrow moves to the
list.
"""

import wx

import slash_commands
from spoken import count_of
from ui import announce
from ui.dark_mode import ThemedDialog
from ui.lists import ListBox


# How long typing has to pause before the matches are said.
SAY_MATCHES_MS = 500

NOT_STARTED = ("Claude has not started yet, so only the commands Claudio "
               "does itself are listed.")


class CommandsDialog(ThemedDialog):
    def __init__(self, parent, commands, claude_listed=True):
        """`commands`: from slash_commands.all_commands. `claude_listed`:
        whether the CLI's own are among them."""
        super().__init__(parent, title="Commands",
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self._commands = list(commands)
        self._shown = list(self._commands)
        self._say_later = None
        # Public result, read by the caller after ShowModal == wx.ID_OK.
        self.chosen = None

        panel = wx.Panel(self)
        outer = wx.BoxSizer(wx.VERTICAL)
        if not claude_listed:
            note = wx.StaticText(panel, label=NOT_STARTED)
            note.Wrap(self.FromDIP(600))
            outer.Add(note, 0, wx.ALL, 10)
        outer.Add(wx.StaticText(panel, label="&Search commands:"), 0,
                  wx.LEFT | wx.RIGHT | wx.TOP, 10)
        self.search = wx.TextCtrl(panel)
        outer.Add(self.search, 0, wx.EXPAND | wx.ALL, 10)
        outer.Add(wx.StaticText(panel, label="&Commands:"), 0,
                  wx.LEFT | wx.RIGHT, 10)
        self.list = ListBox(
            panel, choices=[slash_commands.row(c) for c in self._shown])
        if self._shown:
            self.list.SetSelection(0)
        outer.Add(self.list, 2, wx.EXPAND | wx.ALL, 10)
        outer.Add(wx.StaticText(panel, label="&About this command:"), 0,
                  wx.LEFT | wx.RIGHT, 10)
        self.details = wx.TextCtrl(panel,
                                   style=wx.TE_MULTILINE | wx.TE_READONLY)
        outer.Add(self.details, 1, wx.EXPAND | wx.ALL, 10)

        row = wx.BoxSizer(wx.HORIZONTAL)
        row.AddStretchSpacer()
        use = wx.Button(panel, wx.ID_OK, "&Use")
        use.SetDefault()
        close = wx.Button(panel, wx.ID_CANCEL, "C&lose")
        row.Add(use, 0, wx.ALL, 5)
        row.Add(close, 0, wx.ALL, 5)
        outer.Add(row, 0, wx.EXPAND)

        self._notifier = announce.sink(panel, outer, "Commands",
                                         on_destroy=self._stop_saying)

        panel.SetSizer(outer)
        self.SetInitialSize(self.FromDIP(wx.Size(660, 600)))
        self.CentreOnParent()

        self.search.Bind(wx.EVT_TEXT, lambda _e: self._on_search())
        self.search.Bind(wx.EVT_KEY_DOWN, self._on_search_key)
        self.list.Bind(wx.EVT_LISTBOX, lambda _e: self._show_selected())
        # Double-click, or Enter on the list, which wx maps to the same event.
        self.list.Bind(wx.EVT_LISTBOX_DCLICK, lambda _e: self._use())
        use.Bind(wx.EVT_BUTTON, lambda _e: self._use())

        self._show_selected()

    def selected(self):
        index = self.list.GetSelection()
        if 0 <= index < len(self._shown):
            return self._shown[index]
        return None

    def _show_selected(self):
        command = self.selected()
        self.details.SetValue(slash_commands.details(command) if command else "")
        self.details.SetInsertionPoint(0)

    def _on_search(self):
        self._shown = slash_commands.matching(self._commands,
                                              self.search.GetValue())
        self.list.Set([slash_commands.row(c) for c in self._shown])
        if self._shown:
            self.list.SetSelection(0)
        self._show_selected()
        if self._say_later is not None:
            self._say_later.Stop()
        self._say_later = wx.CallLater(SAY_MATCHES_MS, self._say_matches)

    def _say_matches(self):
        self._say_later = None
        if not self.search.HasFocus():
            return
        count = len(self._shown)
        if not count:
            text = "No commands match."
        else:
            text = (f"{count_of(count, 'command')}. "
                    f"{slash_commands.row(self._shown[0])}")
        self._notifier.say(text, announce.MOST_RECENT, "status")

    def _on_search_key(self, event):
        if event.GetKeyCode() == wx.WXK_DOWN and self._shown:
            self.list.SetFocus()
            return
        event.Skip()

    def _use(self):
        command = self.selected()
        if command is None:
            self._notifier.say("No command is selected.", announce.ALL,
                               "status")
            return
        self.chosen = command
        self.EndModal(wx.ID_OK)

    def _stop_saying(self):
        if self._say_later is not None:
            self._say_later.Stop()
            self._say_later = None
