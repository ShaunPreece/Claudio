"""Insert a file (Ctrl+Shift+I): search the project for a file to mention in the
message, or browse any folder with the system's Open dialog.

The search is the CLI's own @ typeahead (`Engine.suggest_files`), asked as the
user types and answered through `show`. Choosing a folder searches inside it,
as the typeahead does. The search box is the first tab stop and nothing here
calls SetFocus: Windows focuses it as the dialog activates (see
ui/text_dialog.py). A native dialog cannot announce anything by itself, so the
match count is raised by a provider of our own (`announce`).
"""

import os

import wx

import attach
from ui import announce
from ui.dark_mode import ThemedDialog
from ui.lists import ListBox
from ui.worker import when_answered


# Long enough that a word typed at speed is asked for once.
SEARCH_DELAY_MS = 200
# The CLI builds its file index in the background for about a second after
# it starts, matching nothing meanwhile, so an empty answer is asked again
# once before it is believed.
RETRY_EMPTY_MS = 1500


class AttachDialog(ThemedDialog):
    def __init__(self, parent, cwd, ask):
        """`ask(query)` returns a future for the matching paths, which fails
        with a sentence to say. After ShowModal returns wx.ID_OK, `chosen`
        holds absolute paths."""
        super().__init__(parent, title="Insert a file",
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self._cwd = cwd
        self._ask = ask
        self._suggestions = []
        self._asked = None
        self._timer = None
        self._quiet = True
        self._retried = None
        self.chosen = []

        panel = wx.Panel(self)
        outer = wx.BoxSizer(wx.VERTICAL)
        outer.Add(wx.StaticText(panel, label="&Search the project:"),
                  0, wx.LEFT | wx.RIGHT | wx.TOP, 10)
        self.search = wx.TextCtrl(panel)
        outer.Add(self.search, 0, wx.EXPAND | wx.ALL, 10)
        outer.Add(wx.StaticText(panel, label="&Matches:"),
                  0, wx.LEFT | wx.RIGHT, 10)
        self.list = ListBox(panel)
        outer.Add(self.list, 1, wx.EXPAND | wx.ALL, 10)

        row = wx.BoxSizer(wx.HORIZONTAL)
        row.AddStretchSpacer()
        self.attach_button = wx.Button(panel, wx.ID_OK, "&Insert")
        self.attach_button.SetDefault()
        row.Add(self.attach_button, 0, wx.ALL, 5)
        browse = wx.Button(panel, label="&Browse other folders...")
        row.Add(browse, 0, wx.ALL, 5)
        row.Add(wx.Button(panel, wx.ID_CANCEL, "Cancel"), 0, wx.ALL, 5)
        outer.Add(row, 0, wx.EXPAND)

        self._notifier = announce.sink(panel, outer, "Insert a file",
                                         on_destroy=self._stop_timer)

        panel.SetSizer(outer)
        self.SetInitialSize(self.FromDIP(wx.Size(620, 460)))
        self.CentreOnParent()

        self.search.Bind(wx.EVT_TEXT, self._on_typed)
        self.search.Bind(wx.EVT_KEY_DOWN, self._on_search_key)
        self.list.Bind(wx.EVT_LISTBOX_DCLICK, lambda _e: self._choose())
        self.attach_button.Bind(wx.EVT_BUTTON, lambda _e: self._choose())
        browse.Bind(wx.EVT_BUTTON, lambda _e: self._browse())

        # The project's top level, before anything is typed.
        wx.CallAfter(self._run_search, quiet=True)

    # ---- searching -------------------------------------------------------

    def _on_typed(self, _event):
        if self._timer is not None:
            self._timer.Stop()
        self._timer = wx.CallLater(SEARCH_DELAY_MS, self._run_search)

    def _run_search(self, quiet=False):
        self._timer = None
        self._quiet = quiet
        query = self._asked = self.search.GetValue()
        when_answered(self._ask(query),
                      lambda paths: self.show(query, paths),
                      lambda exc: self.show(query, [], str(exc)),
                      owner=self)

    def show(self, query, suggestions, error=None):
        """The matches for `query`. An answer to anything but the latest
        query is dropped: they can arrive out of order."""
        if query != self._asked:
            return
        self._suggestions = list(suggestions)
        self.list.Set([attach.row(s) for s in self._suggestions])
        if self._suggestions:
            self.list.SetSelection(0)
        elif query and not error and self._retried != query:
            self._retried = query
            self._timer = wx.CallLater(RETRY_EMPTY_MS, self._run_search,
                                       self._quiet)
            return
        if not self._quiet:
            self._say(error or attach.counted(len(self._suggestions)))
        elif error:
            self._say(error)

    def _say(self, text):
        if self.IsActive():
            self._notifier.say(text, announce.MOST_RECENT, "status")

    def _on_search_key(self, event):
        # Down goes to the matches, as in a combo box, so the first one is
        # reached without a Tab.
        if event.GetKeyCode() == wx.WXK_DOWN and self._suggestions:
            self.list.SetFocus()
            return
        event.Skip()

    # ---- choosing --------------------------------------------------------

    def _choose(self):
        index = self.list.GetSelection()
        if not 0 <= index < len(self._suggestions):
            self._say("Nothing is selected.")
            return
        suggestion = self._suggestions[index]
        if attach.is_folder(suggestion):
            # Searches inside it. ChangeValue raises no text event, so the
            # search is not asked for twice.
            self.search.ChangeValue(attach.native(suggestion))
            self.search.SetInsertionPointEnd()
            self._run_search()
            return
        self.chosen = [os.path.join(self._cwd, attach.native(suggestion))]
        self.EndModal(wx.ID_OK)

    def _browse(self):
        dlg = wx.FileDialog(self, "Insert a file", style=wx.FD_OPEN
                            | wx.FD_FILE_MUST_EXIST | wx.FD_MULTIPLE)
        try:
            if dlg.ShowModal() != wx.ID_OK:
                return
            self.chosen = dlg.GetPaths()
        finally:
            dlg.Destroy()
        self.EndModal(wx.ID_OK)

    def _stop_timer(self):
        if self._timer is not None:
            self._timer.Stop()
            self._timer = None
