"""Claude Code's installation report: how Claude Code is installed on this
computer, in a text box to read line by line or copy for somebody helping.

THE REPORT ARRIVES AFTER THE WINDOW OPENS. Its probes, `claude doctor` among
them, can take most of a minute, so the box opens holding a line that says
so, and the report replaces it with the caret left where the user put it.
Its arrival is said only to somebody in the box: anywhere else it would cut
off what they are reading.
"""

import updater
from system_names import COMPUTER
from ui.text_dialog import VoicedTextDialog
from ui.worker import run_off_ui


TITLE = "Claude Code installation report"
PENDING = "Gathering the installation report. This can take a minute."
READY = "The installation report is ready."


class ClaudeReportDialog(VoicedTextDialog):
    activity = "report"

    def __init__(self, parent):
        super().__init__(
            parent, TITLE,
            f"How Claude Code is installed on this {COMPUTER}, for anybody "
            "helping you with it.",
            "&Report:", PENDING, (600, 460))

    def set_report(self, text):
        """Replace the report, keeping the caret where the user left it, and
        say so to somebody reading it."""
        if not self:
            return
        caret = self.text.GetInsertionPoint()
        self.text.ChangeValue(text)
        self.text.SetInsertionPoint(min(caret, self.text.GetLastPosition()))
        if self.text.HasFocus():
            self.say(READY)


def show_report(parent, version=None, check=None):
    """The report window, until it is closed. `version` and `check` are what
    a check has just found, so the report does not probe them again:
    winget's check alone can take a minute."""
    dialog = ClaudeReportDialog(parent)

    def build():
        return updater.installation_report(version, check)

    run_off_ui(build, dialog.set_report,
               lambda exc: dialog.set_report(
                   f"The installation report could not be built: {exc}"),
               owner=dialog, name="claude-installation-report")
    try:
        dialog.ShowModal()
    finally:
        dialog.Destroy()
