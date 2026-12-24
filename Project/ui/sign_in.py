"""Signing in to Claude, from Log in or change account and from first-run setup
(`welcome_window`). Both sign in inside Claudio (`sign_in_dialog`), with a
terminal running Claude Code's /login as the fallback (`TERMINAL_LOGIN`).
"""

import background
import login
import permissions
import settings
import updater
from system_names import SHORTCUT_KEY
from ui import account_info_dialog, claude_health, sign_in_dialog


# The terminal fallback opens Claude Code's own /login menu rather than
# `claude auth login`, which goes straight to a subscription sign-in: the menu
# also offers a Console (API billing) account and the cloud providers, which
# the in-app sign-in does not. --ax-screen-reader drops the borders and
# animations a screen reader would otherwise read out.
TERMINAL_LOGIN = "claude --ax-screen-reader /login"


def onboarding_needed():
    """True until sign-in has been offered, a projects folder is set and,
    where the system asks for permissions, they have been offered. The
    folder cannot be skipped: leaving setup without one asks again at the
    next launch."""
    saved = settings.read_all()
    return not (settings.SIGN_IN_OFFERED.get(saved)
                and settings.PROJECTS_ROOT.get(saved)
                and not permissions_owed(saved))


def permissions_owed(saved=None):
    """Setup's permissions step is still to come: until it has been through,
    the background is not started, as it would bring up the system's prompts
    unexplained."""
    return permissions.NEEDED and not settings.PERMISSIONS_OFFERED.get(saved)


def setup_needed():
    """Whether a launch opens the Welcome window rather than a project:
    Claude Code is missing, or a setup step is still owed."""
    return not updater.is_installed() or onboarding_needed()


def start_background():
    """Voice input's listener lives in the background Claudio, so a window
    opening starts it, but only once there is something to speak into: Claude
    Code installed and setup done. Started any earlier, it would serve
    nothing, and a background that predates the install believes Claude Code
    is missing."""
    if updater.is_installed() and not onboarding_needed():
        background.start_for_window()


def account_check_line(status):
    """What `claude auth status` answered, for signin.log, without the email
    address or organisation: whether a free account was recognised, or why
    nobody could be told apart from no account at all."""
    if not isinstance(status, dict):
        return "no answer"
    if "error" in status:
        return f"failed: {status['error']}"
    return (f"loggedIn={status.get('loggedIn')} "
            f"subscriptionType={status.get('subscriptionType')}")


def account_opening(status):
    """The Sign in window's `Opening`, from `claude auth status` data, when
    somebody is signed in; None when nobody is, or it cannot be told, for the
    caller's own words.

    A FREE LOGIN IS NOT OFFERED AS ONE TO KEEP. Claude Code reports it as
    signed in, and it fails only once Claude Code is used."""
    if not (isinstance(status, dict) and status.get("loggedIn") is True):
        return None
    email = status.get("email")
    who = f" as {email}" if email else ""
    if updater.on_free_plan(status):
        return sign_in_dialog.Opening(
            f"You are signed in{who}. {sign_in_dialog.FREE_PLAN_WORDS} "
            "To sign in with a different account now, press Continue. "
            "Otherwise press Later.", "&Later")
    plan = account_info_dialog.plan_label(status)
    on = f", on the {plan} plan" if plan else ""
    return sign_in_dialog.Opening(
        f"You are signed in{who}{on}. Do you want to keep using this "
        "account?\n\nTo use a different one, press Switch account and your "
        "browser will open at the Claude sign-in page.",
        "&Keep this account", keeping=True)


def sign_in(parent, after_success, opening, cwd=None):
    """Sign in inside Claudio, opening the terminal if the user chooses it or
    the in-app sign-in fails and they accept it. Returns (outcome, account,
    terminal sentence): `account` is as `sign_in_dialog.sign_in` gives it,
    and the sentence says what happened to the terminal, empty unless one was
    asked for."""
    outcome, account = sign_in_dialog.sign_in(parent, after_success, opening)
    said = ""
    if outcome == sign_in_dialog.TERMINAL:
        said = open_login_terminal(cwd, TERMINAL_LOGIN)
    return outcome, account, said


def open_login_terminal(cwd, command):
    """Open a terminal running `command`, and say what to do there or, if
    none would open, what to run."""
    opened = updater.open_claude_terminal(cwd=cwd, command=command)
    login.log(f"terminal opened: {bool(opened)}")
    if opened:
        return ("A terminal has opened. Follow its prompts to finish signing "
                "in, then return to Claudio. If a conversation was already "
                "running, start a new one after you sign in.")
    return ("Could not open a terminal automatically. Open a terminal "
            f"yourself and run: {command}")


class SignIn:
    """The Claude menu's Log in or change account, for one window."""

    def __init__(self, frame):
        self.frame = frame
        # From the command until the Sign in window closes. A second probe's
        # answer would otherwise open a second window over the first.
        self._under_way = False

    def on_login_account(self, _event=None):
        if self._under_way:
            return
        self._under_way = True
        self.frame.transcript.announce("Checking your account, please wait.")
        # Who is signed in first, as setup asks, so the window can say so,
        # from a health check that asks it. A check that fails opens the
        # window as if nobody were signed in.
        claude_health.check(self.frame, claude_health.SIGN_IN,
                            then=self._checked)

    def _checked(self, report):
        if claude_health.stops_sign_in(report):
            self._under_way = False
            if self.frame:
                self.frame.transcript.focus_input()
            return
        self._sign_in(report.account if report else None)

    def _sign_in(self, status):
        login.log(f"account check: {account_check_line(status)}")
        try:
            self._open_window(status)
        finally:
            self._under_way = False

    def _open_window(self, status):
        frame = self.frame
        if not frame:
            return
        opening = account_opening(status) or sign_in_dialog.Opening()
        # A conversation in progress is kept: it would be lost to a restart,
        # so the user is told how to move onto the new login instead.
        keep = frame.conversation_in_progress()
        outcome, _account, said = sign_in(
            frame,
            f"Start a new conversation, with {SHORTCUT_KEY}+N, to use this account."
            if keep else "", opening, cwd=frame.cwd)
        if said:
            frame.notify(said, "Sign in")
        if outcome == sign_in_dialog.SIGNED_IN and not keep and frame.engine:
            frame.restart_engine()
        frame.transcript.focus_input()
