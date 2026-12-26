"""Saying what is wrong with the Claude Code on this computer, when
`claude_health.check` finds something, and removing a second copy when the
user chooses to.

A healthy result says nothing. A problem gets one window: what is wrong, the
fix, and the installation report. Claude Code missing altogether is setup's
and the Claude menu's to handle (`claude_install`), so it gets no window
here.

REMOVING A COPY IS ALWAYS ASKED, AND KEEP IS WHERE THE WINDOW OPENS. The
window says what removing means, so nobody fears losing work: only that copy
of the program goes, and everything the user has is in the Claude folder
every copy shares. After a removal the remaining copy is asked who is signed
in, and the answer is said, so a sign-in that had already lapsed is not
blamed on the removal.
"""

import wx

import claude_health
import updater
from applog import log
from system_names import COMPUTER
from ui import window_chrome
from ui.claude_report_dialog import show_report
from ui.dark_mode import ThemedDialog
from ui.paragraphs import add_paragraphs
from ui.progress_dialog import ProgressDialog
from ui.worker import run_off_ui


# The moments a check runs, as the log names them.
WINDOW_OPENED = "window opened"
SIGN_IN = "before signing in"
SESSION_FAILED = "Claude did not start"
AFTER_UPDATE = "after an update"
AFTER_REMOVAL = "after removing a copy"

CHECK_ITEM = "Check for Claude Code updates, on the Claude menu"
LOGIN_ITEM = "Log in or change account, on the Claude menu"

# What a fault in the copy in use is likely to explain, at each moment.
_CONSEQUENCE = {
    SESSION_FAILED: ", and that is likely why Claude did not start",
    SIGN_IN: ", and that would stop signing in from working",
}

_METHOD_WORDS = {
    "npm": ("the npm copy", "installed with npm"),
    "native": ("the copy from Anthropic's installer",
               "from Anthropic's installer"),
    updater.MANAGER: (f"the {updater.MANAGER_NAME} copy",
                      f"installed with {updater.MANAGER_NAME}"),
}

_COUNTS = {2: "two", 3: "three", 4: "four"}

# The window's answers, beside wx.ID_CANCEL for Keep or Close.
REMOVE = wx.NewIdRef()
REPORT = wx.NewIdRef()

# How often a result waits to be shown while a dialog is open over the window.
_WAIT_MS = 500

# What this process has shown, so a session failing after the window-open
# check reported the same thing does not report it twice.
_shown = set()
_under_way = False


# ---- the words ---------------------------------------------------------------

def copy_name(copy):
    """"the npm copy", for a sentence."""
    words = _METHOD_WORDS.get(copy.method)
    return words[0] if words else f"the copy at {copy.path}"


def _copy_listed(copy):
    words = _METHOD_WORDS.get(copy.method)
    where = words[1] if words else f"at {copy.path}"
    said = f"version {copy.version}" if copy.version else f"which {copy.why}"
    return f"one {where}, {said}"


def _joined(items):
    """Items that hold commas of their own are parted by a comma too, so
    "and" does not run into the last one's version."""
    if len(items) == 1:
        return items[0]
    if len(items) == 2 and not any("," in item for item in items):
        return " and ".join(items)
    return ", ".join(items[:-1]) + ", and " + items[-1]


def _capital(text):
    return text[:1].upper() + text[1:]


def _fault(report):
    """What is wrong with the copy in use, as a phrase that follows its
    name, or "" when nothing is."""
    copy = report.in_use
    if claude_health.NO_ANSWER in report.problems:
        return f"which {copy.why}"
    if claude_health.TOO_OLD in report.problems:
        return "which is out of date"
    if claude_health.NO_ACCOUNT_CHECK in report.problems:
        return "which could not say who is signed in"
    return ""


def to_remove(report):
    """The copy a several-copies window offers to remove, or None when it
    offers none: the copy in use when it has a fault and another copy works,
    otherwise the first other copy, broken ones first. Never a copy Claudio
    does not know how to remove."""
    if claude_health.SEVERAL_COPIES not in report.problems:
        return None
    in_use, others = report.copies[0], report.copies[1:]
    if _fault(report):
        candidate = in_use if any(c.works for c in others) else None
    else:
        candidate = next((c for c in others if not c.works), others[0])
    if candidate is None or candidate.method not in _METHOD_WORDS:
        return None
    return candidate


def several_copies_text(report, when):
    """(title, text) of the window for more than one copy on the path."""
    copies = report.copies
    count = _COUNTS.get(len(copies), str(len(copies)))
    title = f"{_capital(count)} copies of Claude Code"
    paras = [f"Claudio found {count} copies of Claude Code on this "
             f"{COMPUTER}: {_joined([_copy_listed(c) for c in copies])}."]
    in_use = report.in_use
    fault = _fault(report)
    gone = to_remove(report)
    if fault:
        paras.append(f"Claudio is using {copy_name(in_use)}, {fault}"
                     f"{_CONSEQUENCE.get(when, '')}.")
    else:
        other = gone or copies[1]
        paras.append(f"Claudio is using {copy_name(in_use)}. "
                     f"{_capital(copy_name(other))} is not used, but a second "
                     "copy can change how updates behave.")
    if gone is not None:
        shared = ("which both copies share" if len(copies) == 2
                  else "which every copy shares")
        rest = ("the remaining copy carries on" if len(copies) == 2
                else "the remaining copies carry on")
        paras.append(
            f"Removing {copy_name(gone)} is safe to do. It removes only that "
            "copy of the program, and nothing you have done is lost: your "
            "projects, files, conversations, settings and sign-in are kept "
            f"in your own Claude folder, {shared}, and {rest} with all of "
            "them.")
    return title, "\n\n".join(paras)


def one_copy_text(report, when):
    """(title, text) of the window for a fault in the only copy that could
    be used."""
    copy = report.in_use
    app, command = updater.MANUAL_INSTALL
    reinstall = (f"Reinstalling Claude Code usually fixes this. Open {app} "
                 f"and run:\n\n{command}\n\nThen reopen Claudio.")
    consequence = _CONSEQUENCE.get(when, "")
    if claude_health.NO_ANSWER in report.problems:
        return ("Claude Code is not answering",
                f"Claude Code is installed on this {COMPUTER}, but it "
                f"{copy.why} when Claudio asked for its version"
                f"{consequence}.\n\n{reinstall}")
    if claude_health.TOO_OLD in report.problems:
        return ("Claude Code is out of date",
                f"This {COMPUTER} has Claude Code {copy.version}, and Claudio "
                f"needs version {claude_health.MIN_VERSION} or later"
                f"{consequence}.\n\nTo update it, choose {CHECK_ITEM}.")
    error = (report.account or {}).get("error", "")
    return ("Claude Code could not check your account",
            f"Claude Code {copy.version} answered, but when Claudio asked it "
            f"who is signed in, it said: {error}{consequence}.\n\n"
            f"{reinstall}")


def account_line(account):
    """Who the remaining copy says is signed in, after a removal."""
    if isinstance(account, dict) and account.get("loggedIn") is True:
        email = account.get("email")
        return (f"You are still signed in as {email}." if email
                else "You are still signed in.")
    return ("Nobody is signed in to Claude Code. The removal did not change "
            "this: the sign-in is kept in your Claude folder, which the "
            f"removal did not touch. To sign in, choose {LOGIN_ITEM}.")


# ---- the window ---------------------------------------------------------------

class HealthDialog(ThemedDialog):
    """Ends `REMOVE`, `REPORT`, or wx.ID_CANCEL for Keep or Close. `remove`
    is the Remove button's label, or "" for none."""

    def __init__(self, parent, title, text, remove="", keep="&Close"):
        super().__init__(parent, title=title)
        sizer = wx.BoxSizer(wx.VERTICAL)
        add_paragraphs(self, sizer, text, 460, 12)
        row = wx.BoxSizer(wx.HORIZONTAL)
        row.AddStretchSpacer()
        buttons = []
        if remove:
            buttons.append(wx.Button(self, REMOVE, remove))
        keep_button = wx.Button(self, wx.ID_CANCEL, keep)
        buttons.append(keep_button)
        buttons.append(wx.Button(self, REPORT, "&Show the installation report"))
        for button in buttons:
            row.Add(button, 0, wx.ALL, 5)
            button.Bind(wx.EVT_BUTTON,
                        lambda event: self.EndModal(event.GetId()))
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 7)
        self.SetEscapeId(wx.ID_CANCEL)
        self.SetSizerAndFit(sizer)
        self.CentreOnParent()
        # The least destructive answer. No default button: this can open
        # straight after another window, whose closing Enter would press it.
        window_chrome.start_on(keep_button)


# ---- the flows ----------------------------------------------------------------

def stops_sign_in(report):
    """Whether signing in cannot work with the Claude Code this report found.
    Missing altogether is left to the sign-in window, which says so."""
    return (report is not None and report.blocking
            and claude_health.MISSING not in report.problems)


def check_on_open(frame):
    """When a window opens: nothing, unless Claude Code's files have changed
    since the last check with nothing to say."""
    if claude_health.known_settled():
        return
    check(frame, WINDOW_OPENED)


def check(parent, when, then=None):
    """Check off the UI thread and, on a problem, show the window over
    `parent`. `then(report)`, if given, gets the last report once any window
    has closed: after a removal, the remaining copy's."""
    global _under_way
    if _under_way and then is None:
        return
    _under_way = True

    def done(report):
        global _under_way
        _under_way = False
        _when_free(parent, lambda: _present(parent, report, when, then))

    def failed(exc):
        global _under_way
        _under_way = False
        log(f"health check ({when}) failed: {exc}", name="claude-code")
        if then is not None:
            then(None)

    run_off_ui(lambda: claude_health.check(when), done, failed,
               owner=parent, name="claude-health")


def _when_free(parent, show):
    """`show` now, or once no dialog of the window's own is open over it: a
    check that ends while another window is up waits for it to close rather
    than opening on top of it."""
    if not parent:
        return
    if window_chrome.behind_a_modal(parent):
        wx.CallLater(_WAIT_MS, _when_free, parent, show)
        return
    show()


def _present(parent, report, when, then):
    key = (report.problems, report.copies[0].path if report.copies else "")
    quiet = (claude_health.settled(report)
             or report.problems == (claude_health.MISSING,)
             or (when == SESSION_FAILED and key in _shown))
    if quiet:
        if then is not None:
            then(report)
        return
    _shown.add(key)
    gone = to_remove(report)
    if claude_health.SEVERAL_COPIES in report.problems and (
            gone is not None or not report.blocking):
        title, text = several_copies_text(report, when)
        remove = f"&Remove {copy_name(gone)}" if gone else ""
        keep = ("&Close" if gone is None
                else "&Keep both" if len(report.copies) == 2
                else "&Keep them all")
    else:
        title, text = one_copy_text(report, when)
        remove, keep = "", "&Close"
    while True:
        dlg = HealthDialog(parent, title, text, remove, keep)
        try:
            answer = dlg.ShowModal()
        finally:
            dlg.Destroy()
        if answer != REPORT:
            break
        show_report(parent)
    log(f"health window ({when}): {'removed' if answer == REMOVE else 'kept'}",
        name="claude-code")
    if (answer != REMOVE
            and report.problems == (claude_health.SEVERAL_COPIES,)):
        claude_health.keep_copies(report)
    if answer == REMOVE:
        after = _remove(parent, gone)
        if after is not None and not after.healthy:
            # Opened after the removal's window has closed and the focus has
            # settled, or its first control is never read.
            wx.CallAfter(_present, parent, after, AFTER_REMOVAL, then)
            return
        report = after or report
    if then is not None:
        then(report)


def _remove(parent, copy):
    """Remove `copy` in a window that stays up until it ends, and say what
    the remaining copy reports. The new report, or None if the removal
    failed."""
    name = copy_name(copy)
    result = [None]

    def start(dialog):
        def work():
            ok, output = updater.remove_copy(copy.method, copy.path)
            log(f"removing {copy.path}: {'done' if ok else 'failed'} "
                f"{output.strip()[-400:]}", name="claude-code")
            if not ok:
                return ok, output, None
            # What is on the path has changed, so the memoised copy is
            # stale.
            updater.forget_detection()
            return ok, output, claude_health.check(AFTER_REMOVAL)

        def done(got):
            ok, output, report = got
            result[0] = report
            if not ok:
                lines = [line for line in output.splitlines() if line.strip()]
                dialog.finish(
                    "Removal failed",
                    f"{_capital(name)} could not be removed. "
                    "Nothing else was changed. The Status box has the error.",
                    "&Close", complete=False,
                    details="\n".join(lines[-6:]) or "No error was given.")
                return
            dialog.finish("Copy removed", _removed_text(name, report),
                          "&Close", complete=True)

        run_off_ui(work, done,
                   lambda exc: done((False, f"The removal could not be run: "
                                     f"{exc}", None)),
                   owner=dialog, name="claude-remove-copy")

    dlg = ProgressDialog(parent, f"Removing {name}", f"Removing {name}.",
                         "Removal progress:", start, still="removing")
    try:
        dlg.ShowModal()
    finally:
        dlg.Destroy()
    return result[0]


def _removed_text(name, report):
    first = f"{_capital(name)} is removed."
    if report is None or report.in_use is None:
        return first
    now = report.in_use
    said = f", version {now.version}" if now.version else ""
    text = f"{first} Claudio now uses {copy_name(now)}{said}."
    if report.account is not None:
        text += " " + account_line(report.account)
    if not report.healthy:
        text += (" Claude Code still has a problem, which Claudio describes "
                 "next.")
    return text
