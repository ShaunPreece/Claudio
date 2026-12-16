"""Show the app's Claude Code update window and a question box over a real
conversation, so a screen reader's handling of them can be tested on demand.

The update window offers an install only when an update genuinely is
available, which is rare and cannot be arranged, so this is the way to hear
it: the window opens on the check, an update is offered three seconds later,
and Install runs a pretend update that fails after six seconds. Details opens
the installation report, which arrives three seconds after it opens. Nothing
is installed.

WHAT IT TESTS, beyond updates: whether a native modal is announced when it
opens over the conversation, as every dialog in the app does. This builds the
same arrangement (a real NativeTranscript, focus in the message box) and opens
the real dialogs over it.

Run:  .venv\\Scripts\\python.exe DevTools\\modal_announce_check.py
      .venv\\Scripts\\python.exe DevTools\\modal_announce_check.py --theme light

It BLOCKS on each dialog by design, waiting for a person, so it cannot be run
unattended. --dry builds each dialog and moves it through every stage without
showing it, so a change to a dialog's interface fails there too.
"""
import os
import sys


sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "Project"))

import wx

import display_scaling
from _transcript_frame import TranscriptFrame
from ui.claude_report_dialog import ClaudeReportDialog
from ui.claude_update_dialog import ClaudeUpdateDialog
from ui.spoken_steps import SpokenSteps


REPORT = "\n".join([
    "Claude Code installation report.",
    "",
    r"Claudio will use: C:\Users\example\AppData\Local\Microsoft\WinGet"
    r"\Links\claude.exe",
    "",
    "Version: 2.1.268",
    "Installed by: winget. Claudio updates it with winget.",
    "Update check: an update to 2.1.270 is available.",
])

OFFER_TITLE = "Claude Code 2.1.270 is available"
OFFER = ("Claude Code 2.1.270 is available. You have 2.1.268. Installing it "
         "pauses Claude in every Claudio window, and each conversation "
         "carries on when it finishes.")
RUNNING = "Installing the Claude update now. This can take a few minutes."

FAILED = (
    "The update did not complete. If another Claude session is open "
    "(including a terminal), close it and try again."
)


class Probe(TranscriptFrame):
    def __init__(self, theme, dry=False):
        self._dry = dry
        super().__init__("Modal announcement check", theme)
        self.view.append(
            "Claude",
            "Focus is in the conversation, exactly as it is in the real app "
            "when a dialog opens. Each dialog below appears over this window.",
        )
        self.view.focus_input()
        wx.CallLater(1500, self.run_dialogs)

    def run_dialogs(self):
        print()
        if self._dry:
            self._dry_run()
            print("--dry: window, conversation and dialogs built, every stage "
                  "run, nothing shown.")
            self.Close()
            return

        print("--- A question box: Claude still working in another window")
        dlg = wx.MessageDialog(
            self,
            "Claude is still working in another Claudio window: Claudio "
            "Project 2. example.\n\nUpdating stops that reply part way. The "
            "conversation is kept and carries on after the update.",
            "Claude is still working", wx.YES_NO | wx.ICON_QUESTION)
        dlg.SetYesNoLabels("&Update now", "&Not now")
        try:
            answer = dlg.ShowModal()
        finally:
            dlg.Destroy()
        print(f"    answered: {'Update now' if answer == wx.ID_YES else 'Not now'}")
        self.view.focus_input()

        print("--- The update window: the check, an offer, then a failure")
        self._window = ClaudeUpdateDialog(
            self, self._pretend_update, self._show_report, self._say_waiting)
        self._spoken = SpokenSteps(lambda: self._window)
        wx.CallLater(3000, self._offer)
        try:
            self._window.ShowModal()
        finally:
            self._spoken.close()
            self._window.Destroy()
            self._window = None
        print("    closed")

        print("\nAll dialogs answered. If your screen reader announced each one "
              "on open, modals over the conversation are announced.")
        self.Close()

    def _dry_run(self):
        """Every stage of both dialogs, through the calls the app makes."""
        window = ClaudeUpdateDialog(self, lambda: None, lambda: None,
                                    lambda: None)
        try:
            window.offer(OFFER_TITLE, OFFER, "&Install")
            window.start_running(RUNNING)
            window.show_running(RUNNING)
            window.finish("Claude Code update failed", FAILED, details=True)
            window.say(FAILED)
        finally:
            window.Destroy()
        report = ClaudeReportDialog(self)
        try:
            report.set_report(REPORT)
        finally:
            report.Destroy()

    def _present(self, show, sentence):
        """As the app's controller does: change the window, then say what it
        now says, each queued behind the last."""
        self._spoken.change(show)
        self._spoken.say(sentence)

    def _offer(self):
        if self._window:
            self._present(lambda d: d.offer(OFFER_TITLE, OFFER, "&Install"),
                          OFFER)

    def _pretend_update(self):
        print("    Install pressed")
        self._present(lambda d: d.start_running(RUNNING), RUNNING)
        wx.CallLater(6000, self._present,
                     lambda d: d.finish("Claude Code update failed", FAILED,
                                        details=True),
                     FAILED)

    def _say_waiting(self):
        self._spoken.say("Still installing. This is a pretend update.")

    def _show_report(self):
        print("    Details pressed")
        report = ClaudeReportDialog(self._window)
        wx.CallLater(3000, report.set_report, REPORT)
        try:
            report.ShowModal()
        finally:
            report.Destroy()


def main():
    theme = "light" if "--theme" in sys.argv and "light" in sys.argv else "dark"
    display_scaling.declare()
    app = wx.App()
    Probe(theme, dry="--dry" in sys.argv).Show()
    app.MainLoop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
