"""MCP servers (Ctrl+Shift+M): every MCP server this conversation has, whether
it is connected and what tools it gives Claude, with buttons to switch one
off or on for this project, to reconnect one, to add one, from fields or
from pasted JSON, to remove one (mcp_config), and to sign in to one. Pasted
JSON can hold several servers, which are added one after another.

Signing in happens in the browser, which takes the front. The status is
asked for every POLL_MS until the server connects or SIGN_IN_WAIT_S runs
out. What is to be said while the browser is in front is held and said when
this dialog is active again, since nothing behind the browser is heard.

Opened with the first status report already in hand, so the list is full as
it takes focus. The list is the first tab stop and the constructor calls no
SetFocus (see ui/text_dialog.py). The window behind a modal dialog cannot
speak, so outcomes are raised by a provider of our own (`announce`).

The rows are rewritten as reports arrive, only where their text changed,
since renaming the focused row is read aloud. While any server is still
connecting the status is asked for again every POLL_MS.
"""

import time

import wx

import mcp_config
import mcp_servers
from ui import announce, choice_dialog
from ui.browser import is_web_address, open_in_browser
from ui.clipboard import copy_to_clipboard
from ui.dark_mode import ThemedDialog
from ui.lists import ListBox
from ui.mcp_add_dialog import McpAddDialog
from ui.mcp_json_dialog import McpJsonDialog
from ui.worker import when_answered


POLL_MS = 2000

# How long a sign-in in the browser is waited for.
SIGN_IN_WAIT_S = 300

INTRO = ("Switching a server off lasts for this project until you switch it "
         "on again. While it is off, Claude cannot use its tools and they "
         "take up none of the conversation's context.")


class McpDialog(ThemedDialog):
    def __init__(self, parent, report, ask_status, toggle, reconnect, add,
                 remove, removed, sign_in):
        """`report`: the first `get_mcp_status` answer. `ask_status()`,
        `toggle(name, enabled)`, `reconnect(name)`, `remove(name, scope)`
        and `sign_in(name)` each return a concurrent.futures.Future for the
        answer, failing with a sentence fit to say. So does `add(name,
        args)` (the `claude` arguments that add it), answered with a second
        future: the new server being switched on, which is what brings it
        into the conversation (see mcp_config). `removed()`: the names
        removed in this conversation."""
        super().__init__(parent, title="MCP servers",
                         style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        self._status_request = ask_status
        self._toggle = toggle
        self._reconnect = reconnect
        self._add = add
        self._remove = remove
        self._removed = removed
        self._sign_in = sign_in
        self._report = report
        self._rows = mcp_servers.rows(())
        self._poll = None
        # A server whose new state is to be said once a report shows it, and
        # what is said before its row.
        self._report_on = None
        self._report_lead = ""
        # A server just added, whose switching on is part of the add.
        self._adding = None
        # Servers still to add, after the one being added, as (name, args).
        self._to_add = []
        # The server being signed in to in the browser, and until when.
        self._signing = None
        self._signing_until = 0.0
        # Whether the last report asked for failed, which is said once.
        self._failing = False
        # What was to be said while another window was in front.
        self._held = ""
        # A change waiting on its answer, so a second press cannot cross it.
        self._changing = None

        panel = wx.Panel(self)
        outer = wx.BoxSizer(wx.VERTICAL)
        outer.Add(wx.StaticText(panel, label="&Servers:"), 0,
                  wx.LEFT | wx.RIGHT | wx.TOP, 10)
        self.list = ListBox(panel)
        outer.Add(self.list, 1, wx.EXPAND | wx.ALL, 10)
        intro = wx.StaticText(panel, label=INTRO)
        intro.Wrap(self.FromDIP(600))
        outer.Add(intro, 0, wx.LEFT | wx.RIGHT, 10)
        outer.Add(wx.StaticText(panel, label="&Details:"), 0,
                  wx.LEFT | wx.RIGHT | wx.TOP, 10)
        self.details = wx.TextCtrl(panel, style=wx.TE_MULTILINE | wx.TE_READONLY)
        outer.Add(self.details, 1, wx.EXPAND | wx.ALL, 10)

        # Wrapping, so a Mac's wider buttons go on to a second line rather
        # than squeeze the last one.
        row = wx.WrapSizer(wx.HORIZONTAL)
        row.AddStretchSpacer()
        self.toggle_button = wx.Button(panel, label="Switch &off")
        self.reconnect_button = wx.Button(panel, label="&Reconnect")
        self.add_button = wx.Button(panel, label="&Add server")
        self.add_json_button = wx.Button(panel, label="Add from &JSON")
        self.remove_button = wx.Button(panel, label="Re&move")
        self.sign_in_button = wx.Button(panel, label="Sign &in")
        close = wx.Button(panel, wx.ID_CANCEL, "&Close")
        for button in (self.toggle_button, self.reconnect_button,
                       self.add_button, self.add_json_button,
                       self.remove_button, self.sign_in_button, close):
            row.Add(button, 0, wx.ALL, 5)
        outer.Add(row, 0, wx.EXPAND)

        self._notifier = announce.sink(panel, outer, "MCP servers",
                                         on_destroy=self._stop_polling)

        panel.SetSizer(outer)
        self.SetInitialSize(self.FromDIP(wx.Size(660, 560)))
        self.CentreOnParent()

        self.list.Bind(wx.EVT_LISTBOX, lambda _e: self._show_selected())
        self.toggle_button.Bind(wx.EVT_BUTTON, lambda _e: self._on_toggle())
        self.reconnect_button.Bind(wx.EVT_BUTTON,
                                   lambda _e: self._on_reconnect())
        self.add_button.Bind(wx.EVT_BUTTON, lambda _e: self._on_add())
        self.add_json_button.Bind(wx.EVT_BUTTON,
                                  lambda _e: self._on_add_json())
        self.remove_button.Bind(wx.EVT_BUTTON, lambda _e: self._on_remove())
        self.sign_in_button.Bind(wx.EVT_BUTTON, lambda _e: self._on_sign_in())
        self.Bind(wx.EVT_ACTIVATE, self._on_activate)

        self._apply_report(report)

    # ---- the list --------------------------------------------------------

    def selected(self):
        """The selected server, or None on the sign-in row or nothing."""
        return self._rows.server_at(self.list.GetSelection())

    def _is_removed(self, server):
        return server.name in self._rows.removed

    def _apply_report(self, report):
        self._report = report
        self._failing = False
        current = self.selected()
        on_sign_in = (self._rows.sign_in_index is not None
                      and self.list.GetSelection() == self._rows.sign_in_index)
        servers = mcp_servers.parse(report)
        rows = mcp_servers.rows(servers, self._removed())
        same = ([s.name for s in rows.servers]
                == [s.name for s in self._rows.servers]
                and len(rows.texts) == len(self._rows.texts))
        self._rows = rows
        if same:
            for index, text in enumerate(rows.texts):
                if self.list.GetString(index) != text:
                    self.list.SetString(index, text)
        else:
            self.list.Set(list(rows.texts))
            added = rows.index_of(self._report_on or "")
            if self._report_lead and added is not None:
                self.list.SetSelection(added)
            elif current is not None and rows.index_of(current.name) is not None:
                self.list.SetSelection(rows.index_of(current.name))
            elif on_sign_in and rows.sign_in_index is not None:
                self.list.SetSelection(rows.sign_in_index)
            elif rows.texts:
                self.list.SetSelection(0)
        self._show_selected()
        self._schedule_poll(servers)
        self._say_reported(servers)
        self._say_signed_in(servers)

    def _show_selected(self):
        server = self.selected()
        if server is not None:
            text = mcp_servers.details(server, self._is_removed(server))
        elif self._rows.waiting:
            text = mcp_servers.sign_in_details(self._rows.waiting)
        else:
            text = "Claude Code reports no MCP servers for this project."
        if self.details.GetValue() != text:
            self.details.ChangeValue(text)
        self._sync_buttons()

    def _sync_buttons(self):
        """Labels only. Every button stays enabled and, pressed when it
        cannot act, says why (`_why_not`): a disabled button leaves the Tab
        order and seems to vanish."""
        server = self.selected()
        label = "Switch &off" if server is None or server.is_on else "Switch &on"
        if self.toggle_button.GetLabel() != label:
            self.toggle_button.SetLabel(label)

    def _why_not(self, action):
        """Why `action` cannot be done now, or None (`mcp_servers.why_not`)."""
        server = self.selected()
        return mcp_servers.why_not(
            action, server,
            changing=bool(self._changing or self._to_add),
            removed=bool(server and self._is_removed(server)),
            waiting=len(self._rows.waiting))

    def _refused(self, action):
        """Say why `action` cannot be done, and True, or False if it can."""
        why = self._why_not(action)
        if why:
            self._say(why)
        return bool(why)

    def _schedule_poll(self, servers, owed=False):
        """Ask again in a while, if anything in the list has still to settle
        or the user is `owed` how a change ended up."""
        if self._poll is not None:
            return
        if (owed or any(s.status == "pending" for s in servers)
                or self._signing is not None):
            self._poll = wx.CallLater(POLL_MS, self._on_poll)

    def _when(self, answer, done, failed):
        """`done(result)` or `failed(sentence)` once `answer` is settled,
        unless this dialog has closed by then."""
        when_answered(answer, done, lambda exc: failed(str(exc)), owner=self)

    def _ask_status(self):
        self._when(self._status_request(), self._apply_report,
                   self._status_failed)

    def _status_failed(self, error):
        """Said once, and held while the browser is in front. Asked again as
        after a report, since the next request may be answered: without one, a
        server stays "connecting" and a finished sign-in is never said."""
        if not self._failing:
            self._failing = True
            self._say(f"Could not get the servers. {error}", hold=True)
        self._sign_in_overdue()
        self._schedule_poll(mcp_servers.parse(self._report),
                            owed=self._report_on is not None)

    def _sign_in_overdue(self):
        """Give up quietly on a sign-in once SIGN_IN_WAIT_S has passed."""
        if self._signing is not None and time.monotonic() > self._signing_until:
            self._signing = None

    def _title(self, name):
        return next((s.title for s in self._rows.servers + self._rows.waiting
                     if s.name == name), name)

    def _on_poll(self):
        self._poll = None
        self._ask_status()

    def _say_reported(self, servers):
        """Once a reconnected or added server has settled, say how it ended
        up."""
        if self._report_on is None or self._adding is not None:
            return
        server = next((s for s in servers if s.name == self._report_on), None)
        if server is None or server.status == "pending":
            return
        self._report_on = None
        self._say(self._report_lead + mcp_servers.row(server))
        self._report_lead = ""

    def _say_signed_in(self, servers):
        """Once a server being signed in to has connected, say so."""
        if self._signing is None:
            return
        server = next((s for s in servers if s.name == self._signing), None)
        if server is not None and server.status in ("needs-auth", "pending"):
            self._sign_in_overdue()
            return
        self._signing = None
        if server is not None:
            self._say(mcp_servers.signed_in(server), hold=True)

    # ---- changes ---------------------------------------------------------

    def _on_toggle(self):
        if self._refused("toggle"):
            return
        server = self.selected()
        name, enabled = server.name, not server.is_on
        self._changing = name
        self._sync_buttons()
        self._when(self._toggle(name, enabled),
                   lambda _none: self._toggled(name, enabled, None),
                   lambda error: self._toggled(name, enabled, error))

    def _on_reconnect(self):
        if self._refused("reconnect"):
            return
        server = self.selected()
        self._changing = server.name
        self._sync_buttons()
        self._say(mcp_servers.outcome("reconnect", server.title))
        name = server.name
        self._when(self._reconnect(name),
                   lambda _none: self._reconnected(name, None),
                   lambda error: self._reconnected(name, error))

    def _on_add(self):
        if self._refused("add"):
            return
        dlg = McpAddDialog(self)
        try:
            if dlg.ShowModal() != wx.ID_OK:
                return
            spec = dlg.spec()
        finally:
            dlg.Destroy()
        self._add_in_turn([(spec.name.strip(), mcp_config.add_args(spec))])

    def _on_add_json(self):
        if self._refused("add"):
            return
        dlg = McpJsonDialog(self)
        try:
            if dlg.ShowModal() != wx.ID_OK:
                return
            scope = dlg.scope_value()
            adds = [(name, mcp_config.add_json_args(name, config, scope))
                    for name, config in dlg.servers]
        finally:
            dlg.Destroy()
        self._add_in_turn(adds)

    def _add_in_turn(self, adds):
        self._to_add = list(adds)
        self._add_next()

    def _add_next(self):
        name, args = self._to_add.pop(0)
        self._changing = name
        self._sync_buttons()
        self._say(f"Adding {name}.")
        self._when(self._add(name, args),
                   lambda switching_on: self._added(name, switching_on),
                   lambda error: self._add_failed(name, error))

    def _on_remove(self):
        if self._refused("remove"):
            return
        server = self.selected()
        dlg = wx.MessageDialog(self, mcp_servers.remove_question(server),
                               "Remove MCP server",
                               wx.YES_NO | wx.NO_DEFAULT | wx.ICON_QUESTION)
        dlg.SetYesNoLabels("&Remove", "&Keep it")
        try:
            if dlg.ShowModal() != wx.ID_YES:
                return
        finally:
            dlg.Destroy()
        name, scope = server.name, server.scope
        self._changing = name
        self._sync_buttons()
        self._when(self._remove(name, scope),
                   lambda _none: self._removed_now(name, scope, None),
                   lambda error: self._removed_now(name, scope, error))

    def _on_sign_in(self):
        if self._refused("sign_in"):
            return
        waiting = self._rows.waiting
        if len(waiting) == 1:
            server = waiting[0]
        else:
            chosen = choice_dialog.choose(
                self, "&Sign in to which server?", "Sign in",
                [f"{s.title}, {s.source}" for s in waiting])
            if chosen is None:
                return
            server = waiting[chosen]
        self._changing = server.name
        self._sync_buttons()
        # Said now, while this dialog is still in front to say it.
        self._say(mcp_servers.outcome("sign_in", server.title))
        name = server.name
        self._when(self._sign_in(name),
                   lambda answer: self._signing_in(name, answer or {}),
                   lambda error: self._sign_in_refused(name, error))

    # ---- answers --------------------------------------------------------

    def _finished(self):
        """The change in flight has its answer: the buttons are free again."""
        self._changing = None
        self._sync_buttons()

    def _toggled(self, name, enabled, error):
        self._finished()
        self._say(mcp_servers.outcome("toggle", self._title(name), enabled,
                                      error))
        self._ask_status()

    def _reconnected(self, name, error):
        self._finished()
        if error:
            self._say(mcp_servers.outcome("reconnect", self._title(name),
                                          error=error))
        else:
            # Said once a report shows how it ended (`_say_reported`).
            self._report_on = name
            self._report_lead = ""
        self._ask_status()

    def _added(self, name, switching_on):
        self._finished()
        self._adding = name
        self._report_on = name
        self._report_lead = "Added "
        self._when(switching_on,
                   lambda _none: self._switched_on(name, None),
                   lambda error: self._switched_on(name, error))

    def _switched_on(self, name, error):
        """The add's own switching on: the settled row says how the last
        one went, and each before it is said as it is added."""
        title = self._title(name)
        self._adding = None
        if error or self._to_add:
            self._report_on = None
            self._report_lead = ""
        if error:
            self._say(f"Added {title}, but could not switch it on. {error}")
        elif self._to_add:
            self._say(f"Added {title}.")
        if self._to_add:
            self._add_next()
        else:
            self._ask_status()

    def _add_failed(self, name, error):
        self._finished()
        self._say(mcp_servers.outcome("add", name, error=error))
        if self._to_add:
            self._add_next()
        else:
            # Servers added before this one are not in the list yet.
            self._ask_status()

    def _removed_now(self, name, scope, error):
        self._finished()
        if not error:
            self._apply_report(self._report)
        self._say(mcp_servers.outcome(
            "remove", self._title(name), error=error,
            place=mcp_servers.SCOPE_PLACES.get(scope)))

    def _signing_in(self, name, answer):
        self._finished()
        self._signing = name
        if answer.get("requiresUserAction") and answer.get("authUrl"):
            self._signing_until = time.monotonic() + SIGN_IN_WAIT_S
            self._open_sign_in(answer["authUrl"])
        else:
            # Already signed in: the next report shows it connected.
            self._signing_until = time.monotonic()
        self._ask_status()

    def _open_sign_in(self, url):
        """Open the sign-in page. Without a browser the dialog would wait in
        silence, so the address goes on the clipboard to paste into one."""
        if not is_web_address(url):
            self._say("The server's sign-in address is not a web page, so "
                      f"Claudio did not open it. The address is {url}",
                      hold=True)
            return
        if open_in_browser(url):
            return
        if copy_to_clipboard(url):
            self._say("Could not open a browser. The sign-in address is on "
                      "the clipboard: paste it into your browser.", hold=True)
        else:
            self._say(f"Could not open a browser. The sign-in address is {url}",
                      hold=True)

    def _sign_in_refused(self, name, error):
        self._finished()
        self._say(mcp_servers.outcome("sign_in", self._title(name),
                                      error=error))

    # ---- speech ----------------------------------------------------------

    def _say(self, text, hold=False):
        """Say `text` if this dialog is in front. With `hold`, otherwise
        say it when it is in front again."""
        if self.IsActive():
            self._notifier.say(text, announce.ALL, "status")
        elif hold:
            self._held = text

    def _on_activate(self, event):
        event.Skip()
        if not event.GetActive():
            return
        if self._held:
            text, self._held = self._held, ""
        elif self._signing is not None:
            title = next((s.title for s in self._rows.waiting
                          if s.name == self._signing), self._signing)
            text = mcp_servers.still_signing_in(title)
        else:
            return
        # After the focus the activation brings has been read: ALL queues
        # behind it.
        wx.CallAfter(self._say, text)

    def _stop_polling(self):
        if self._poll is not None:
            self._poll.Stop()
            self._poll = None
