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

Claude Code opens the browser itself, and the page it opens hands the login
back by itself. Claudio, being in front, lets the browser take the front
(`foreground.let_any_take_front`). When that page still does not come to the
front, Claudio brings the browser's window forward if the page arrived in
one, and otherwise opens the link Claude Code printed, which ends at a page
showing a code to paste: an extra step, so only the last resort.
"""

import os
import threading
import time
from typing import NamedTuple

import wx

import foreground
import login
import updater
from ui import announce
from ui.browser import open_in_browser
from ui.clipboard import copy_to_clipboard
from ui.dark_mode import ThemedDialog
from ui.paragraphs import add_paragraphs, set_wrapped
from ui.worker import run_off_ui


SIGNED_IN = "signed in"
TERMINAL = "terminal"
CANCELLED = "cancelled"
FAILED = "failed"

_WRAP_DIP = 500

# How long, after Continue, a browser already running gets to show the page,
# and one not running to open a window at all, before Claudio opens the page
# itself. A new tab usually arrives within 2 seconds and a browser starting
# from cold within 10, so both leave a margin.
_RUNNING_WAIT = 5.0
_COLD_WAIT = 15.0
# How long a window the page arrived in gets to come to the front by itself
# before it is brought forward.
_ARRIVAL_GRACE = 1.0
_BROWSER_POLL = 0.2

# How long a reply to a pasted code waits before it is spoken. A rejection
# leaves the process waiting for another code, while the success line is
# followed by the exit at once and is said by the result dialog instead.
_REPLY_SETTLE_MS = 1000

_WAITING = "Waiting for you to sign in in your browser. Press to return to it"

_TITLE = "Sign in to Claude"

_COMES_BACK = ("Claudio comes back to the front by itself once you are signed "
               "in.")
_HELP = ("If the website shows a code instead, or the browser does not open, "
         "come back here: there is a button for each.")


class Opening(NamedTuple):
    """How the first dialog opens: `intro` comes ahead of what will happen,
    and `way_out` names the button that leaves without signing in.

    `keeping` is for somebody already signed in with an account that works.
    The dialog then asks `intro` alone, as a question, with the way out first
    and the default: opened on Continue under text about signing in, it reads
    as a demand to sign in again."""
    intro: str = ""
    way_out: str = "Cancel"
    keeping: bool = False


# Said wherever a login turns out to be on the free plan (`updater.on_free_plan`),
# which signs in like any other and fails only when Claude Code is used.
FREE_PLAN_WORDS = (
    "This account is on the free Claude plan, which Claude Code cannot use. "
    "Upgrade it to Pro or another paid plan on claude.ai, or sign in with a "
    "different account."
)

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


def page_window(before, now):
    """The browser window the sign-in page arrived in, from its windows
    ({handle: title}) when the login started and now: a new one, or one whose
    title changed, as a browser's does when a tab opens. None if none has.

    A page that leaves its window's title as it was is not seen, and a title
    that changes by itself, such as a count of unread messages, is taken for
    the page."""
    for handle, title in now.items():
        if before.get(handle) != title:
            return handle
    return None


class _WaitingDialog(ThemedDialog):
    """Explains what will happen, then stays open while the user signs in in
    the browser.

    NOTHING STARTS UNTIL CONTINUE. The browser takes the foreground the moment
    the login starts, so a login started as the dialog opens cuts its text
    off after a word.
    """

    def __init__(self, parent, opening=Opening()):
        super().__init__(parent, title=("Your Claude account"
                                        if opening.keeping else _TITLE),
                         style=wx.DEFAULT_DIALOG_STYLE)
        self._keeping = opening.keeping
        self.outcome = None
        self.reason = ""
        self.account = None

        # Every control straight on the dialog, no wx.Panel: see
        # `add_paragraphs`.
        outer = wx.BoxSizer(wx.VERTICAL)
        add_paragraphs(self, outer, opening.intro if opening.keeping else (
            (f"{opening.intro}\n\n" if opening.intro else "")
            + "Claude Code needs a paid Claude plan: Pro, Max, Team or "
            "Enterprise. A free Claude account cannot sign in to it. To use "
            "an Anthropic Console account, which is billed by use, choose Use "
            "a terminal instead.\n\n"
            "When you press Continue, your browser opens at the Claude "
            f"sign-in page. Sign in there and approve access. {_COMES_BACK}"
            f"\n\n{_HELP}"
        ), wrap_dip=_WRAP_DIP, border=10)
        self._paragraphs = list(self.GetChildren())

        # TAB ORDER IS CREATION ORDER, so controls are made in the order they
        # are used. Only what the current stage needs is shown: before
        # Continue, Continue and the terminal; after it, the two ways a sign-in
        # can need help, each of which opens the code dialog.
        row = wx.BoxSizer(wx.HORIZONTAL)
        if opening.keeping:
            self.cancel_btn = wx.Button(self, wx.ID_CANCEL, opening.way_out)
            row.Add(self.cancel_btn, 0, wx.ALL, 5)
        self.continue_btn = wx.Button(
            self, label="&Switch account" if opening.keeping else "C&ontinue")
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

        if not opening.keeping:
            self.cancel_btn = wx.Button(self, wx.ID_CANCEL, opening.way_out)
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
        (self.cancel_btn if opening.keeping
         else self.continue_btn).SetDefault()

        self.login = login.Login(on_change=lambda: wx.CallAfter(self._changed))
        self._begun = False
        # What Continue does once the login has begun: return to the browser,
        # until Claudio has had to open the page itself.
        self._continue_action = self._return_to_browser
        # The browser window the sign-in page opened in, once seen.
        self._browser = None
        self._returning = False
        # The code dialog while it is open, and the number of replies to a
        # code already passed on.
        self._code_dialog = None
        self._replies_heard = 0

    def _relayout(self):
        # Sized to what is shown: the intro paragraph changes the height and
        # the buttons on offer the width, so a fixed size cuts some off.
        self.Layout()
        self.Fit()

    def _on_continue(self, _event):
        if self._begun:
            self._continue_action()
            return
        self._begun = True
        self.terminal_btn.Hide()
        self.code_btn.Show()
        self.no_browser_btn.Show()
        if self._keeping:
            self._stop_asking()
        # "Later" or "Keep this account" no longer fits once it has begun.
        self.cancel_btn.SetLabel("Cancel")
        self._relayout()
        # Renamed, not hidden or disabled: it has focus, and either would drop
        # it. The new name is what a user coming back here hears first, and it
        # is what tells them the browser is open behind.
        self.continue_btn.SetLabel(_WAITING)
        # Claude Code runs hidden and hands the link on, so the browser is
        # started by a process that is not in front, or is already running
        # and receives it: either way Windows can open the page behind.
        # Granted here, while this window is certainly in front.
        foreground.let_any_take_front()
        # OFF THE UI THREAD: starting the login can first have to find Claude
        # Code, which may run `claude doctor` and npm, and a window waiting on
        # them stops responding.
        threading.Thread(target=self._start_login, name="signin-start",
                         daemon=True).start()

    def _start_login(self):
        # The browser's windows before the login starts, so the one the page
        # arrives in can be told apart.
        browser = foreground.default_browser()
        before = foreground.windows_of(browser) if browser else {}
        login.log("starting Claude Code's sign-in")
        try:
            self.login.start()
        except login.LoginError as exc:
            login.log(f"could not start: {exc}")
            wx.CallAfter(self._start_failed, str(exc))
            return
        self._watch_for_browser(browser, before)

    def _start_failed(self, reason):
        if self and self.outcome is None:
            self._end(FAILED, reason)

    def _stop_asking(self):
        """From the question about keeping the account to the waiting stage
        every sign-in has: its title, text, default and button order."""
        self.SetTitle(_TITLE)
        for static, text in zip(self._paragraphs, (
                "Sign in in your browser and approve access. " + _COMES_BACK,
                _HELP), strict=True):
            set_wrapped(static, text, self.FromDIP(_WRAP_DIP))
        self.continue_btn.SetDefault()
        outer = self.GetSizer()
        self.cancel_btn.GetContainingSizer().Detach(self.cancel_btn)
        outer.Add(self.cancel_btn, 0, wx.ALIGN_RIGHT | wx.ALL, 10)
        self.cancel_btn.MoveAfterInTabOrder(self.no_browser_btn)

    def _watch_for_browser(self, browser, before):
        """Note the browser window that takes the foreground after the login
        starts, with the sign-in page in it. Claude Code opens the browser
        itself, so this is the only way to learn which window it is.

        A window the page arrived in that stays behind is brought forward;
        if none arrives, Claudio opens the page itself.

        ONLY THE DEFAULT BROWSER'S WINDOW COUNTS. Any window can take the
        foreground meanwhile, the Alt+Tab switcher among them, and the
        waiting button would then return the user to that."""
        ours = os.getpid()
        passed_over = set()
        deadline = time.monotonic() + (_RUNNING_WAIT if before
                                       else _COLD_WAIT)
        arrived = arrived_at = None
        while self.outcome is None:
            now = time.monotonic()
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
            if browser and arrived is None:
                arrived = page_window(before, foreground.windows_of(browser))
                if arrived is not None:
                    arrived_at = now
                    login.log(f"page arrived behind: {arrived} "
                              f"{foreground.window_title(arrived)!r}")
            if arrived is not None and now - arrived_at >= _ARRIVAL_GRACE:
                self._bring_page_forward(arrived)
                return
            if arrived is None and now >= deadline:
                login.log("browser window: the page never arrived")
                wx.CallAfter(self._open_page_ourselves)
                return
            time.sleep(_BROWSER_POLL)

    def _bring_page_forward(self, handle):
        """On the watcher's thread. A window that will not come forward is
        treated as if the page never arrived."""
        try:
            landed, note = foreground.raise_window(handle)
        except Exception as exc:
            landed, note = False, f"{type(exc).__name__}: {exc}"
        login.log(f"brought the page forward: landed={landed}"
                  + (f", {note}" if note else ""))
        if landed:
            self._browser = handle
        else:
            wx.CallAfter(self._open_page_ourselves)

    def _open_page_ourselves(self):
        """Open the link Claude Code printed, whose page shows a code, and
        make Continue the way to paste it. If no browser opens, Continue puts
        the link on the clipboard instead. Either is said by renaming
        Continue, which keeps focus while Claudio is in front.

        Left alone once the user has found a way of their own: the code
        dialog open, or the sign-in over."""
        if (not self or self.outcome is not None or self.login.finished
                or self._code_dialog is not None):
            return
        url = self.login.url
        if not url:
            login.log("no sign-in link to open")
            return
        # A browser already running receives the link from the shell, not
        # from Claudio, so it needs the same grant.
        foreground.let_any_take_front()
        if open_in_browser(url):
            login.log("opened the sign-in page ourselves")
            self._continue_action = lambda: self._on_code_shown(None)
            self.continue_btn.SetLabel(
                "The sign-in page is open in your browser. When it shows a "
                "code, press here to paste it")
        else:
            login.log("could not open the sign-in page")
            self._continue_action = lambda: self._on_no_browser(None)
            self.continue_btn.SetLabel(
                "Your browser did not open. Press here to copy the sign-in "
                "link")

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


def sign_in(parent, after_success="", opening=Opening()):
    """Sign in inside Claudio. Returns (outcome, account).

    outcome is SIGNED_IN (account is `claude auth status` data), TERMINAL (the
    user chose the terminal, which the caller opens), CANCELLED or FAILED.
    `after_success` is added to the success message, for what happens next.
    """
    # Every way the window ends is logged, so a log with no login output in
    # it still says whether Continue was ever pressed.
    login.log(f"sign-in window opened ({opening.way_out.replace('&', '')})")
    waiting = _WaitingDialog(parent, opening)
    try:
        waiting.ShowModal()
        outcome, reason, account = (waiting.outcome, waiting.reason,
                                    waiting.account)
    finally:
        waiting.Destroy()
    login.log(f"outcome: {outcome}" + (f", {reason}" if reason else ""))
    if outcome in (TERMINAL, CANCELLED):
        return outcome, None

    _bring_forward(parent)
    if outcome == SIGNED_IN:
        who = account.get("email") or "your account"
        text = f"You are signed in to Claude as {who}."
        if updater.on_free_plan(account):
            text += f"\n\n{FREE_PLAN_WORDS}"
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
            login.log("outcome: terminal, chosen after the sign-in failed")
            return TERMINAL, None
    finally:
        result.Destroy()
    return outcome, account
