"""The Project Launcher's status, from the notification area icon: what the
phone can reach, and what the launcher was asked to open.

The launcher is a phone feature. Its window holds the Claude session the phone
talks to and is never worked in on the PC, so the icon offers this dialog
rather than the window, and Show conversation is here for when the phone says
a project could not be opened and the transcript says why.
"""

import wx

import background
import project_tools
from ui.clipboard import copy_to_clipboard
from ui.text_dialog import VoicedTextDialog


ID_COPY_LINK = wx.NewIdRef()
ID_SHOW = wx.NewIdRef()
ID_TURN_OFF = wx.NewIdRef()

NOTHING_YET = "None yet."


def status(frame):
    """The launcher window `frame`'s state in a sentence or two."""
    remote = frame.remote
    if frame.updates.paused:
        said = ("Claude is paused for a Claude Code update. Remote Control "
                "comes back on when the update finishes.")
    elif remote.active:
        said = ("Remote Control is on. Your phone lists the launcher under "
                f"Code as {remote.listed_name}.")
    elif remote.problem:
        said = f"Remote Control is off. Claude said: {remote.problem}"
    elif not remote.auto:
        said = "Remote Control is off, so your phone cannot reach the launcher."
    else:
        said = "Remote Control is starting."
    if not project_tools.projects_root():
        said += " " + background.LAUNCHER_ON_NO_ROOT
    return said


class LauncherStatusDialog(VoicedTextDialog):
    """`ShowModal()` returns wx.ID_CANCEL, ID_SHOW or ID_TURN_OFF. Copy
    session link acts in place and says so, so it never closes the dialog."""

    def __init__(self, parent, frame):
        super().__init__(
            parent, "Project Launcher status", status(frame),
            "&Projects the launcher was asked to open, newest first:",
            "\n".join(frame.open_log) or NOTHING_YET, (560, 380),
            buttons=((wx.ID_CANCEL, "&Close"),
                     (ID_COPY_LINK, "Copy session &link"),
                     (ID_SHOW, "&Show conversation"),
                     (ID_TURN_OFF, "Turn &off Project Launcher")),
        )
        self._url = frame.remote.url
        self.Bind(wx.EVT_BUTTON, self._on_copy, id=ID_COPY_LINK)

    def _on_copy(self, _event):
        if not self._url:
            self.say("There is no session link to copy: Remote Control is "
                     "not on.")
        elif copy_to_clipboard(self._url):
            self.say("The session link is copied.")
        else:
            self.say("The session link could not be copied.")
