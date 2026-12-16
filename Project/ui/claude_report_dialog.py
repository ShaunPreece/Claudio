"""Claude Code's installation report: how Claude Code is installed on this
computer, in a text box to read line by line or copy for somebody helping.

THE REPORT ARRIVES AFTER THE WINDOW OPENS. Its probes, `claude doctor` among
them, can take most of a minute, so the box opens holding a line that says
so, and the report replaces it with the caret left where the user put it.
Its arrival is said only to somebody in the box: anywhere else it would cut
off what they are reading.
"""

from system_names import COMPUTER
from ui.text_dialog import VoicedTextDialog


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
