"""Signing in to Claude inside Claudio, with a terminal as the fallback.

Two modals in turn: a dialog OPENING is the only time a screen reader reads its
whole text (JAWS reads the first line of text replaced in an open dialog and
stops), and a wx dialog has no live regions. The waiting dialog stays up while
the user signs in in the browser and ends itself when the login does; the
result dialog then opens and is read in full. Anything that changes while the
waiting dialog is open is said by renaming the button that has focus, which is
the one change a reader re-reads.

A code the website shows is asked for in a third modal over the waiting one
(`_CodeDialog`), so Tab stays on the box, OK and Cancel until it is answered.

CLAUDIO IS BROUGHT BACK TO THE FRONT before the result opens. The user finishes
in the browser, and a result dialog opening behind it is never heard.
"""

import os
import threading
import time

import wx

import foreground
import login
import updater
from ui import announce
from ui.clipboard import copy_to_clipboard
from ui.dark_mode import ThemedDialog
from ui.paragraphs import add_paragraphs, set_wrapped
from ui.worker import run_off_ui


SIGNED_IN = "signed in"
TERMINAL = "terminal"
CANCELLED = "cancelled"
FAILED = "failed"

_WRAP_DIP = 500

# How long to watch for the browser taking the foreground after the login
# starts. Long enough for a browser that has to start from cold.
_BROWSER_WATCH = 20.0
_BROWSER_POLL = 0.2

# How long a reply to a pasted code waits before it is spoken. A rejection
# leaves the process waiting for another code, while the success line is
# followed by the exit at once and is said by the result dialog instead.
_REPLY_SETTLE_MS = 1000

_WAITING = "Waiting for you to sign in in your browser. Press to return to it"

_TERMINAL_OFFER = (
    "You can sign in using a terminal instead. It asks which kind of account "
    "you have, then opens your browser the same way. If the browser cannot "
    "finish by itself, it shows a code to paste into the terminal."
)


def is_browser(process, browser):
    """Whether a window of `process` can be the browser, `browser` being the
    default browser's executable or "" when it is unknown, when only the
    system's own programs are ruled out."""
    if browser:
        return process == browser
    return bool(process) and process not in foreground.SHELL_PROCESSES


class _WaitingDialog(ThemedDialog):
    """Explains what will happen, then stays open while the user signs in in
    the browser.

    NOTHING STARTS UNTIL CONTINUE. The browser takes the foreground the moment
    the login starts, so a login started as the dialog opens cuts its text
    off after a word.
    """

    def __init__(self, parent, intro="", cancel_label="Cancel"):
        super().__init__(parent, title="Sign in to Claude",
                         style=wx.DEFAULT_DIALOG_STYLE)
        self.outcome = None
        self.reason = ""
        self.account = None

        # Every control straight on the dialog, no wx.Panel: see
        # `add_paragraphs`.
        outer = wx.BoxSizer(wx.VERTICAL)
        add_paragraphs(self, outer, (
            (f"{intro}\n\n" if intro else "")
            + "When you press Continue, your browser opens at the Claude "
            "sign-in page. Sign in there and approve access. Claudio comes "
            "back to the front by itself once you are signed in.\n\n"
            "If the website shows a code instead, or the browser does not "
            "open, come back here: there is a button for each."
        ), wrap_dip=_WRAP_DIP, border=10)

        # TAB ORDER IS CREATION ORDER, so controls are made in the order they
        # are used. Only what the current stage needs is shown: before
        # Continue, Continue and the terminal; after it, the two ways a sign-in
        # can need help, each of which opens the code dialog.
        row = wx.BoxSizer(wx.HORIZONTAL)
        self.continue_btn = wx.Button(self, label="C&ontinue")
        self.continue_btn.Bind(wx.EVT_BUTTON, self._on_continue)
        self.terminal_btn = wx.Button(self, label="Use a &terminal instead")
        self.terminal_btn.Bind(wx.EVT_BUTTON, self._on_terminal)
        self.code_btn = wx.Button(self, label="The website &showed a code")
        self.code_btn.Bind(wx.EVT_BUTTON, self._on_code_shown)
        self.no_browser_btn = wx.Button(self,
                                        label="The &browser did not open")
        self.no_browser_btn.Bind(wx.EVT_BUTTON, self._on_no_browser)
        for button in (self.continue_btn, self.terminal_btn, self.code_btn,
                       self.no_browser_btn):
            row.Add(button, 0, wx.ALL, 5)
        outer.Add(row, 0, wx.ALL, 5)

        self.cancel_btn = wx.Button(self, wx.ID_CANCEL, cancel_label)
        outer.Add(self.cancel_btn, 0, wx.ALIGN_RIGHT | wx.ALL, 10)

        for hidden in (self.code_btn, self.no_browser_btn):
            hidden.Hide()

        self.SetSizer(outer)
        self._relayout()
        self.CentreOnParent()

        # Escape and the title bar arrive here as Cancel, which must stop the
        # login rather than leave it running unseen.
        self.Bind(wx.EVT_BUTTON, self._on_cancel, id=wx.ID_CANCEL)
        self.Bind(wx.EVT_CLOSE, self._on_cancel)
        self.continue_btn.SetDefault()

        self.login = login.Login(on_change=lambda: wx.CallAfter(self._changed))
        self._begun = False
        # The browser window the sign-in page opened in, once seen.
        self._browser = None
        self._returning = False
        # The code dialog while it is open, and the number of replies to a
        # code already passed on.
        self._code_dialog = None
        self._replies_heard = 0

    def _relayout(self):
        # Sized to what is shown: the intro paragraph and the code box change
        # the height, so a fixed size cuts off the buttons.
        self.Layout()
        self.Fit()

    def _on_continue(self, _event):
        if self._begun:
            self._return_to_browser()
            return
        self._begun = True
        self.terminal_btn.Hide()
        self.code_btn.Show()
        self.no_browser_btn.Show()
        # "Later" or "Keep this account" no longer fits once it has begun.
        self.cancel_btn.SetLabel("Cancel")
        self._relayout()
        # Renamed, not hidden or disabled: it has focus, and either would drop
        # it. The new name is what a user coming back here hears first, and it
        # is what tells them the browser is open behind.
        self.continue_btn.SetLabel(_WAITING)
        try:
            self.login.start()
        except login.LoginError as exc:
            self._end(FAILED, str(exc))
            return
        threading.Thread(target=self._watch_for_browser, name="signin-browser",
                         daemon=True).start()

    def _watch_for_browser(self):
        """Note the browser window that takes the foreground after the login
        starts, with the sign-in page in it. Claude Code opens the browser
        itself, so this is the only way to learn which window it is.

        ONLY THE DEFAULT BROWSER'S WINDOW COUNTS. Any window can take the
        foreground meanwhile, the Alt+Tab switcher among them, and the
        waiting button would then return the user to that."""
        ours = os.getpid()
        browser = foreground.default_browser()
        passed_over = set()
        deadline = time.monotonic() + _BROWSER_WATCH
        while time.monotonic() < deadline and self.outcome is None:
            found = foreground.front_window()
            if found:
                front, pid, title = found
                if pid != ours:
                    process = foreground.process_name(pid)
                    if is_browser(process, browser):
                        self._browser = front
                        login.log(f"browser window: {front} {title!r} "
                                  f"{process}")
                        return
                    if front not in passed_over:
                        passed_over.add(front)
                        login.log(f"not the browser ({browser or 'unknown'}): "
                                  f"{front} {title!r} {process}")
            time.sleep(_BROWSER_POLL)
        login.log("browser window: never took the foreground")

    def _return_to_browser(self):
        if self._returning:
            return
        self._returning = True
        # Off the UI thread: the foreground poll waits, and a UI Automation
        # client must not run on a thread that owns windows.
        threading.Thread(target=self._raise_browser, name="signin-return",
                         daemon=True).start()

    def _raise_browser(self):
        handle = self._browser
        landed = False
        if handle and foreground.window_exists(handle):
            try:
                landed, note = foreground.raise_window(handle)
                if note:
                    login.log(f"return to browser: {note}")
            except Exception as exc:
                login.log(f"return to browser: {type(exc).__name__}: {exc}")
        wx.CallAfter(self._returned, landed)

    def _returned(self, landed):
        if not self:
            return
        self._returning = False
        if landed:
            # Put back for the next return: the user hears it then.
            self.continue_btn.SetLabel(_WAITING)
            return
        # Renaming the focused button is the announcement.
        self.continue_btn.SetLabel(
            "Your browser window could not be found. If it did not open, "
            "choose The browser did not open. Press to try again")

    def _changed(self):
        if not self or self.outcome is not None:
            return
        if self.login.replies != self._replies_heard:
            self._replies_heard = self.login.replies
            wx.CallLater(_REPLY_SETTLE_MS, self._code_answered,
                         self._replies_heard)
        if not self.login.finished:
            return
        if self.login.cancelled:
            return
        if not self.login.succeeded:
            reason = ("Claude Code did not start the sign-in."
                      if not self.login.started else
                      "Claude Code stopped before the sign-in was approved.")
            self._end(FAILED, reason)
            return
        # Finished cleanly is not proof: ask Claude Code who is signed in. A
        # probe that fails is answered as not signed in.
        run_off_ui(updater.auth_status, self._confirmed,
                   lambda exc: self._confirmed(None),
                   owner=self, name="signin-confirm")

    def _confirmed(self, data):
        if not self or self.outcome is not None:
            return
        if isinstance(data, dict) and data.get("loggedIn") is True:
            self.account = data
            self._end(SIGNED_IN)
        else:
            self._end(FAILED, "Claude Code finished, but reports that you are "
                              "not signed in.")

    def _code_answered(self, count):
        """Claude Code's reply to a code, when it is still waiting for one,
        passed to the code dialog to say."""
        if (not self or self.outcome is not None or self.login.finished
                or count != self.login.replies or self._code_dialog is None):
            return
        self._code_dialog.answered(self.login.reply)

    def _end(self, outcome, reason=""):
        self.outcome = outcome
        self.reason = reason
        if self._code_dialog is not None:
            # Its modal loop runs inside this one's, so it ends first, and
            # this one once that loop has unwound.
            self._code_dialog.EndModal(wx.ID_OK)
            wx.CallAfter(self._end_modal)
            return
        self._end_modal()

    def _end_modal(self):
        if self and self.IsModal():
            self.EndModal(wx.ID_OK)

    def _ask_for_code(self, instruction):
        """The code dialog, until the sign-in ends or the user cancels it."""
        dialog = _CodeDialog(self, instruction, self.login.submit_code)
        self._code_dialog = dialog
        try:
            dialog.ShowModal()
        finally:
            self._code_dialog = None
            dialog.Destroy()

    def _on_code_shown(self, _event):
        self._ask_for_code("&Paste the code from the website here, then press "
                           "Enter.")

    def _on_no_browser(self, _event):
        # The printed link always ends at the page that shows a code, so the
        # box is certain to be needed on this route.
        url = self.login.url
        if not url:
            self.no_browser_btn.SetLabel(
                "No sign-in link yet. The &browser did not open, try again")
            return
        if not copy_to_clipboard(url):
            # Renaming the focused button is the announcement.
            self.no_browser_btn.SetLabel(
                "The clipboard could not be opened. The &browser did not open, "
                "try again")
            return
        self._ask_for_code(
            "The sign-in link is on your clipboard. Paste it into your "
            "browser's address bar and sign in. The website then shows a "
            "code: &paste it here and press Enter.")

    def _on_terminal(self, _event):
        self.login.cancel()
        self._end(TERMINAL)

    def _on_cancel(self, _event):
        if self.outcome is not None:
            return
        self.login.cancel()
        self._end(CANCELLED)


class _CodeDialog(ThemedDialog):
    """The code the website shows, asked for in a modal of its own, so focus
    stays on the box, OK and Cancel until it is answered.

    OK sends the code and leaves the dialog up: the sign-in ending closes it,
    and a rejection is said here, with the code selected so the next paste
    replaces it. Cancel returns to the waiting dialog, where the sign-in is
    still running."""

    def __init__(self, parent, instruction, submit):
        super().__init__(parent, title="Paste the sign-in code",
                         style=wx.DEFAULT_DIALOG_STYLE)
        self._submit = submit
        self._instruction = instruction
        panel = wx.Panel(self)
        outer = wx.BoxSizer(wx.VERTICAL)
        # The static text immediately before an edit box is what Windows
        # reports as the box's name, and it is read when the box takes focus.
        self.label = wx.StaticText(panel, label=instruction)
        self.label.Wrap(self.FromDIP(_WRAP_DIP))
        outer.Add(self.label, 0, wx.LEFT | wx.RIGHT | wx.TOP, 10)
        self.code = wx.TextCtrl(panel)
        outer.Add(self.code, 0, wx.EXPAND | wx.ALL, 10)

        row = wx.BoxSizer(wx.HORIZONTAL)
        # Its own id: wx.ID_OK would end the modal before the code is sent.
        self.ok_btn = wx.Button(panel, wx.ID_ANY, "&OK")
        self.ok_btn.SetDefault()
        self.ok_btn.Bind(wx.EVT_BUTTON, self._on_ok)
        row.Add(self.ok_btn, 0, wx.ALL, 5)
        row.Add(wx.Button(panel, wx.ID_CANCEL, "Cancel"), 0, wx.ALL, 5)
        outer.Add(row, 0, wx.ALIGN_RIGHT | wx.ALL, 5)

        # Says Claude Code's reply to a code: focus stays in the box, where a
        # changed label is not read.
        self._notifier = announce.sink(panel, outer, "Paste the sign-in code")
        panel.SetSizer(outer)
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(panel, 1, wx.EXPAND)
        self.SetSizer(sizer)
        self.Fit()
        self.CentreOnParent()

    def _on_ok(self, _event):
        if not self._submit(self.code.GetValue()):
            wx.Bell()
        self.code.SetFocus()

    def answered(self, reply):
        """Claude Code's reply to the code: said word for word and put in
        front of the instruction, with the code selected for another paste."""
        set_wrapped(self.label,
                    f"{reply.replace('&', '&&')} {self._instruction}",
                    self.FromDIP(_WRAP_DIP))
        self.Fit()
        self.code.SelectAll()
        if self.IsActive():
            self._notifier.say(reply, announce.MOST_RECENT, "status")


class _ResultDialog(ThemedDialog):
    """The outcome, read in full on open. Offers the terminal on failure."""

    def __init__(self, parent, title, text, offer_terminal):
        super().__init__(parent, title=title, style=wx.DEFAULT_DIALOG_STYLE)
        self.chose_terminal = False
        # Straight on the dialog, as `_WaitingDialog` is, so JAWS reads it.
        outer = wx.BoxSizer(wx.VERTICAL)
        add_paragraphs(self, outer, text, wrap_dip=_WRAP_DIP, border=10)
        outer.AddStretchSpacer()

        # Close first, so it is where focus lands as the dialog opens.
        row = wx.BoxSizer(wx.HORIZONTAL)
        self.ok_btn = wx.Button(self, wx.ID_OK,
                                "&Close" if offer_terminal else "&OK")
        self.ok_btn.SetDefault()
        row.Add(self.ok_btn, 0, wx.ALL, 5)
        if offer_terminal:
            terminal_btn = wx.Button(self, label="Sign in using a &terminal")
            terminal_btn.Bind(wx.EVT_BUTTON, self._on_terminal)
            row.Add(terminal_btn, 0, wx.ALL, 5)
        outer.Add(row, 0, wx.ALIGN_RIGHT | wx.ALL, 5)

        self.SetSizer(outer)
        self.Fit()
        self.CentreOnParent()

    def _on_terminal(self, _event):
        self.chose_terminal = True
        self.EndModal(wx.ID_OK)


def _bring_forward(window):
    """Claudio to the front, past the foreground lock the browser now holds."""
    frame = wx.GetTopLevelParent(window)
    try:
        foreground.bring_own_forward(frame)
    except Exception as exc:
        login.log(f"could not bring Claudio forward: {type(exc).__name__}: "
                   f"{exc}")


def sign_in(parent, after_success="", intro="", cancel_label="Cancel"):
    """Sign in inside Claudio. Returns (outcome, account).

    outcome is SIGNED_IN (account is `claude auth status` data), TERMINAL (the
    user chose the terminal, which the caller opens), CANCELLED or FAILED.
    `intro` opens the first dialog, ahead of what will happen; `cancel_label`
    names its way out ("Later" in first-run setup). `after_success` is added
    to the success message, for what happens next.
    """
    waiting = _WaitingDialog(parent, intro, cancel_label)
    try:
        waiting.ShowModal()
        outcome, reason, account = (waiting.outcome, waiting.reason,
                                    waiting.account)
    finally:
        waiting.Destroy()
    if outcome in (TERMINAL, CANCELLED):
        return outcome, None

    _bring_forward(parent)
    if outcome == SIGNED_IN:
        who = account.get("email") or "your account"
        text = f"You are signed in to Claude as {who}."
        if after_success:
            text += f"\n\n{after_success}"
        result = _ResultDialog(parent, "Signed in", text, offer_terminal=False)
    else:
        text = f"Signing in did not finish. {reason}\n\n{_TERMINAL_OFFER}"
        result = _ResultDialog(parent, "Sign in did not finish", text,
                               offer_terminal=True)
    try:
        result.ShowModal()
        if result.chose_terminal:
            return TERMINAL, None
    finally:
        result.Destroy()
    return outcome, account
