"""The window's usage figures and the usage items of the Claude menu's Account
and usage submenu.

The five hour and weekly figures come from the CLI's rate limit event
(`plan_usage`) and the context figure from a control request; both feed the
status bar, and Ctrl+U speaks them. Usage details and Context details run the
real /usage and /context in the session and show what they print in a text
dialog.

THE DETAILS ARE RUN AS SLASH COMMANDS, NOT FETCHED BY CONTROL REQUEST, so the
CLI records their output in the conversation and Claude can be asked about
it. The cost is that it stays in the context: /context prints thousands of
tokens with many MCP servers.

A COMMAND IS ONLY SENT WHILE CLAUDE IS FREE. Sent mid-turn, the CLI holds it
until the turn ends and then runs it as a turn of its own, which the engine
reads as an injected prompt answered late. Held here instead, it goes when
the window has nothing else waiting to send (`send_waiting`).
"""

import wx

import plan_usage
from chat import command_output
from ui.text_dialog import TextDialog
from ui.worker import when_answered


ID_SUMMARY = wx.NewIdRef()
ID_USAGE_DETAILS = wx.NewIdRef()
ID_CONTEXT_DETAILS = wx.NewIdRef()
ID_PAGE = wx.NewIdRef()

# The account usage page: extra usage spending, and figures from other
# devices before this window has any.
PAGE_URL = "https://claude.ai/settings/usage"

# How long Ctrl+U waits for the context figure before speaking without it.
CONTEXT_WAIT_MS = 2000

# Each details command: (dialog title, the dialog's heading, what is said while
# it is fetched).
DETAILS = {
    "usage": ("Usage details",
              "Your plan usage and what is driving it, from Claude Code.",
              "Getting usage details."),
    "context": ("Context details",
                "What is taking up this conversation's context, from Claude "
                "Code.",
                "Getting context details."),
}


class Usage:
    def __init__(self, frame):
        self.frame = frame
        self.plan = None               # plan_usage.Snapshot, from the first reply
        # How full the context window was at the end of the last turn. None
        # until the CLI has answered once.
        self.context_percent = None
        # Bumped by each Ctrl+U and again when answered, so whichever of the
        # context reply and its timeout comes second finds it stale.
        self._request = 0
        self._wanted = None            # a details command waiting for Claude
        self._running = None           # a details command sent, until idle
        self._output = None            # what it printed, shown once idle

    def build(self, menu):
        """Append the usage items to `menu`, the Account and usage submenu."""
        menu.Append(ID_SUMMARY, "Usage &summary\tCtrl+U",
                    "Say how full this conversation's context is and how "
                    "much of your five hour and weekly limits is used")
        menu.Append(ID_USAGE_DETAILS, "Usage &details...",
                    "Show Claude Code's usage report: your limits, when they "
                    "reset and what is using them. Claude can see it too")
        menu.Append(ID_CONTEXT_DETAILS, "&Context details...",
                    "Show what is taking up this conversation's context, "
                    "tool by tool. Claude can see it too")
        menu.Append(ID_PAGE, "Open usage page in &browser",
                    "Open your Claude account usage page in the browser")
        # Each speaks, so each waits for Windows to leave menu mode first.
        frame = self.frame
        frame.Bind(wx.EVT_MENU, lambda _: wx.CallAfter(self.speak),
                   id=ID_SUMMARY)
        frame.Bind(wx.EVT_MENU, lambda _: wx.CallAfter(self.details, "usage"),
                   id=ID_USAGE_DETAILS)
        frame.Bind(wx.EVT_MENU, lambda _: wx.CallAfter(self.details, "context"),
                   id=ID_CONTEXT_DETAILS)
        frame.Bind(wx.EVT_MENU, lambda _: wx.CallAfter(
            frame.open_page, PAGE_URL, "your Claude account usage page",
            "Account usage"), id=ID_PAGE)

    def status_text(self):
        return plan_usage.brief(self.plan, self.context_percent)

    # ---- the figures -----------------------------------------------------

    def note_plan(self, raw):
        snap = plan_usage.parse(raw)
        if snap is None:
            return
        message = plan_usage.alert(self.plan, snap)
        self.plan = snap
        self.frame.refresh_status_fields()
        if message is None:
            return
        self.frame.append("System", message)
        if not self.frame._drive_active():
            self.frame.transcript.announce(message)

    def refresh_context(self):
        """Ask the CLI how full the context window is, for the status bar.

        A CONTROL REQUEST OVER THE LOCAL PIPE, not an API call: it answers
        with what /context shows, from bookkeeping the CLI already holds, so
        asking costs no tokens and nothing against the plan. Asked at the END
        of a turn, which is the only moment the figure can have moved."""
        if self.frame.engine:
            self._ask_context(self._note_context)

    def _ask_context(self, answered):
        """`answered(percent)` on the GUI thread, None if the CLI could not
        say."""
        when_answered(self.frame.engine.request_context_usage(), answered,
                      lambda _exc: answered(None), owner=self.frame)

    def _note_context(self, percent):
        if percent != self.context_percent:
            self.context_percent = percent
            self.frame.refresh_status_fields()

    def speak(self):
        # Spoken as one sentence when the context figure answers, or without it
        # after CONTEXT_WAIT_MS: two announcements would cut each other off.
        self._request += 1
        request = self._request
        if not self.frame.engine:
            self._speak(request, None)
            return

        def answered(percent):
            # Kept for the status bar too.
            self._note_context(percent)
            self._speak(request, percent)

        self._ask_context(answered)
        wx.CallLater(CONTEXT_WAIT_MS, self._speak, request, None)

    def _speak(self, request, context_percent):
        if request != self._request:
            return
        self._request += 1
        parts = []
        if context_percent is not None:
            parts.append(f"Context: {round(context_percent)} percent full.")
        if self.plan is not None:
            parts.append(plan_usage.describe(self.plan))
        else:
            parts.append("Plan usage arrives with Claude's first reply in this "
                         "window. Usage details, under Account and usage in the "
                         "Claude menu, has it now.")
        self.frame.transcript.announce(" ".join(parts))

    # ---- the details commands --------------------------------------------

    def details(self, command):
        if self._running:
            self.frame.transcript.announce(
                f"Still waiting for {DETAILS[self._running][0].lower()}.")
            return
        self._wanted = command
        if self._free():
            self._send()
        else:
            self.frame.transcript.announce(
                f"{DETAILS[command][0]} will open when Claude is free.")

    def _free(self):
        frame = self.frame
        return frame._can_send_now() and not frame.engine.is_busy()

    def _send(self):
        command, self._wanted = self._wanted, None
        if not self.frame.engine.send("/" + command):
            self._wanted = command
            return
        self._running = command
        self._output = None
        self.frame.transcript.announce(DETAILS[command][2])

    def take_output(self, output):
        """True if `output`, an `engine_events.CommandOutput`, is the output
        of the details command running, which is then held for its dialog
        rather than shown in the conversation."""
        if output.idle or output.command != self._running:
            return False
        self._output = output.text
        return True

    def take_result(self, result):
        """True if `result`, an `engine_events.TurnResult`, ends the details
        command running: the dialog follows, so nothing else is said or
        focused."""
        return bool(self._running) and result.command == self._running

    def turn_ended(self):
        """Show the output of the details command whose turn this was. Once
        the turn is over, so that nothing of it is handled under the dialog."""
        if not self._running:
            return
        command, output = self._running, self._output
        self._running = self._output = None
        if output is None:
            self.frame.transcript.announce(
                f"Could not get {DETAILS[command][0].lower()}.")
        else:
            wx.CallAfter(self._show, command, output)

    def send_waiting(self):
        """Send a details command chosen while Claude was busy. For
        `MainFrame.send_waiting`, which sends queued messages ahead of it."""
        if self._wanted and not self._running and self._free():
            self._send()

    def engine_replaced(self):
        """A new engine: a command sent to the old one will never answer."""
        self._running = self._output = None

    def _show(self, command, output):
        title, heading, _ = DETAILS[command]
        self.frame._show_modal(TextDialog, title, heading, "&Details:",
                               command_output.readable(output),
                               (700, 500))
