"""Installing Claude Code with Anthropic's native installer, in a window that
stays up until the install ends. Used by first-run setup and by the Claude
menu's update check when Claude Code is missing.

No Cancel: stopping Anthropic's installer part way can leave a copy that
neither runs nor reinstalls cleanly. Its own timeout (`updater.install`)
bounds the wait.
"""

from typing import NamedTuple

import updater
from applog import log
from system_names import COMPUTER
from ui.progress_dialog import ProgressDialog
from ui.worker import run_off_ui


# How much of the installer's output a failure shows.
_SAID_LINES = 6


class Outcome(NamedTuple):
    """`installed`: usable from this process. `restart`: on disk but not on
    this process's PATH, so Claudio has to be reopened. `version` is "" when
    it is installed but its version could not be read. `details` is the end
    of the installer's output after a failure."""
    installed: bool
    restart: bool
    version: str
    details: str


def failure_text(details):
    """What to do after a failed install, with the command to run by hand.
    Written where it can be read back and copied, never only spoken."""
    app, command = updater.MANUAL_INSTALL
    text = ("Claude Code could not be installed automatically. To install it "
            f"yourself, open {app} and run:\n\n{command}\n\nthen reopen "
            "Claudio.")
    if details:
        text += f"\n\nDetails: {details}"
    return text


def install(parent, next_line, close_line="", on_status=None):
    """Install, in a window owned by `parent`. `next_line` follows "Claude
    Code is installed." and names the Continue button's next step;
    `close_line` ends a failure's message, saying what Close leads to.
    `on_status(text)` follows the state, for a window with a status bar."""
    status = on_status or (lambda _text: None)
    status("Installing Claude Code...")
    result = [Outcome(False, False, "", "")]

    def start(dialog):
        def work():
            # Claude Code may have been installed some other way since the
            # failure, so Try again looks before running the installer over
            # that copy.
            version = _usable_version()
            if version is not None:
                return True, "", version
            ok, output = updater.install()
            return ok, output, _usable_version() if ok else None

        def done(got):
            ok, output, version = got
            result[0] = _finish(dialog, ok, output, version, next_line,
                                close_line, status)

        run_off_ui(work, done,
                   lambda exc: done((False, f"The install could not be run: "
                                     f"{exc}", None)),
                   owner=dialog, name="claude-install")

    dlg = ProgressDialog(
        parent, "Installing Claude Code",
        "Installing Claude Code. This can take a few minutes.",
        "Installation progress:", start, still="installing")
    try:
        dlg.ShowModal()
    finally:
        dlg.Destroy()
    return result[0]


def _usable_version():
    """The installed Claude Code's version, "" if it cannot be read, or None
    if this process cannot run one. Off the GUI thread: it runs claude."""
    # What is on disk may have changed, so the memoised executable is stale.
    updater.forget_detection()
    # The native installer often leaves claude off both this process's PATH
    # and the user's, while still exiting 0.
    updater.ensure_path()
    if updater.is_installed():
        return updater.installed_version() or ""
    return None


def failure_details(output):
    """The status box after a failure: the end of what the installer said,
    for whoever is helping to read or copy."""
    lines = [line.strip() for line in (output or "").splitlines()
             if line.strip()]
    if not lines:
        return "The installer gave no error message."
    return "The error was: " + "\n".join(lines[-_SAID_LINES:])


def _finish(dialog, ok, output, version, next_line, close_line, status):
    """Show the outcome in the install window. `version` is None when Claude
    Code is not usable from this process."""
    if version is not None:
        status("Claude Code is installed")
        installed = (f"Claude Code {version} is installed." if version
                     else "Claude Code is installed.")
        dialog.finish("Claude Code installed", f"{installed} {next_line}",
                      "&Continue", complete=True)
        return Outcome(True, False, version, "")
    if ok:
        status("Restart required")
        dialog.finish(
            "Restart required",
            "Claude Code was installed, but Claudio needs to be restarted to "
            "use it. Close Claudio and open it again.",
            "&Close", complete=True)
        return Outcome(False, True, "", "")
    status("Install failed")
    log(f"Claude Code install failed: {(output or '').strip()[-2000:]}",
        name="claude-install")
    heading = ("Claude Code could not be installed. This is usually the "
               f"internet connection: check that this {COMPUTER} is online, then press "
               "Try again. The Status box has the error.")
    dialog.finish("Install failed", f"{heading} {close_line}".strip(),
                  "&Close", complete=False, retry=True,
                  details=failure_details(output))
    return Outcome(False, False, "", (output or "").strip()[-400:])
