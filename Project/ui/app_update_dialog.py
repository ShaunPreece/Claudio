"""The whole update, in one dialog: the decision, then the download, the check
and the hand-off to the installer.

A REAL MODAL, with the release notes IN THE BODY rather than behind a link.
Them being read before the decision is the point of the whole feature, so they
have to be where the screen reader lands, and a read-only text box is the one
control that can be arrowed through, read with say-all and searched. The
notice that leads here is the part that must never steal the moment; this is
the user having chosen to deal with it.

INSTALL DOES NOT CLOSE THIS DIALOG. The question and its buttons are replaced
by a progress view, and the dialog stays up until the installer is running.
Three reasons, and none of them is about what Claudio looks like the rest of
the time:

- One job gets one surface. A dialog followed by progress in the conversation
  is two arrivals to follow for one piece of work, and the second interrupts
  whatever the reader was saying about the first.
- The user is not handed back to an app that is about to close itself, where
  they would start something they are about to lose.
- Focus is already trapped, so nothing can be typed into by accident while a
  91 MB download runs.

HOW THE PROGRESS VIEW SPEAKS. The stages are notifications
(`VoicedTextDialog.say`), not button names. That keeps the one button a plain
Cancel while there is something to cancel, and lets the last line, that
Claudio is about to close, be said with NOTHING ON SCREEN TO PRESS: a control
under that sentence reads as the step that does it, whatever it is called.
The progress bar is native, which is why it reports itself to NVDA and
Narrator without being asked.
"""

import wx

from ui.text_dialog import VoicedTextDialog


INSTALL = wx.ID_OK
SKIP = wx.ID_NO
LATER = wx.ID_CANCEL

_BUTTONS = (
    (INSTALL, "&Install now"),
    (SKIP, "&Skip this version"),
    (LATER, "&Later"),
)

# The bar's whole range. Per cent rather than bytes, so a download whose size
# the server did not declare can still share the control.
_FULL = 100


class AppUpdateDialog(VoicedTextDialog):
    """`title` is the question, which is also the dialog's accessible name.
    `heading` says what has happened rather than repeating it, so a reader
    reviewing the dialog hears two useful lines instead of one twice. `body`
    opens with the two version numbers and the release date, so that is what
    is announced when focus lands in the text.

    `on_install` is called, one turn of the event loop after Install is
    pressed, with this dialog still up. It is the caller's cue to start the
    download and to drive `say`, `progress`, `offer_close` and
    `nothing_left_to_do` from then on. Every sentence belongs to the caller,
    so the wording for the whole feature stays in one file.
    """

    activity = "update"

    def __init__(self, parent, title, heading, body, on_install):
        super().__init__(
            parent, title, heading, "&What changed:", body, (600, 460),
            buttons=_BUTTONS,
        )
        self._on_install = on_install
        # Read from the download's worker thread, which is why it is a plain
        # flag and not a method call into a window that may be gone.
        self.cancelled = False
        self._downloading = False
        self._gauge = None
        self._gauge_label = None
        self._button = None

        # Later, not Install: a hurried Enter must change nothing. TextDialog
        # makes the first button the default so that a single-button dialog
        # answers Enter, which is the wrong one here.
        later = self.FindWindow(LATER)
        if later:
            later.SetDefault()
        # Escape is wx.ID_CANCEL by default once there is more than one
        # button, which is this same Later; set explicitly so the two cannot
        # drift apart.
        self.SetEscapeId(LATER)

        self.Bind(wx.EVT_BUTTON, self._on_install_pressed, id=INSTALL)
        # The title bar's X, which is the one route out that no button sees.
        self.Bind(wx.EVT_CLOSE, self._on_close)

    # ---- from the question to the progress view --------------------------

    def _on_install_pressed(self, _event):
        """Swallows the event rather than ending the modal, and defers the
        swap: destroying the button being clicked from inside its own handler
        is not safe, and the caller is about to start a thread."""
        wx.CallAfter(self._begin)

    def _begin(self):
        if not self or self._downloading:
            return
        self._downloading = True
        self._show_progress_view()
        self._on_install()

    def _show_progress_view(self):
        """Replace the question with a bar and a Cancel button, and put focus
        on the button: the decision's buttons have just gone, and focus left
        on a hidden control still takes Space. A wx.Gauge is not a tab stop,
        so the bar does not compete for it."""
        self.sizer.Hide(self.label)
        self.sizer.Hide(self.text)
        self.sizer.Hide(self.button_row, recursive=True)

        # The bar's accessible name is this label, the static text created
        # just before it. SetName is wx's own and never reaches a reader.
        self._gauge_label = wx.StaticText(self.panel, label="Update progress:")
        self.sizer.Add(self._gauge_label, 0, wx.LEFT | wx.RIGHT | wx.TOP, 10)
        self._gauge = wx.Gauge(self.panel, range=_FULL)
        self.sizer.Add(self._gauge, 0, wx.EXPAND | wx.ALL, 10)

        row = wx.BoxSizer(wx.HORIZONTAL)
        row.AddStretchSpacer()
        # Its own id, not LATER: a wx.ID_CANCEL button ends the modal by
        # itself, and a cancel here has to stop the download first.
        self._button = wx.Button(self.panel, wx.ID_ANY, "Cancel")
        # Bound on the dialog, as Install is: Escape sends its command event
        # from the button and it arrives here either way, so the two routes
        # out cannot answer differently.
        self.Bind(wx.EVT_BUTTON, self._on_button, id=self._button.GetId())
        self._button.SetDefault()
        row.Add(self._button, 0, wx.ALL, 5)
        self.sizer.Add(row, 0, wx.EXPAND)
        # So Escape reaches the same handler rather than the hidden Later.
        self.SetEscapeId(self._button.GetId())

        self.panel.Layout()
        self._button.SetFocus()

    # ---- what the caller drives ------------------------------------------

    def progress(self, received, total):
        """Move the bar. `total` is 0 when the server did not declare a
        length, which is the one case the bar cannot show as a fraction, so it
        pulses instead of sitting still at nothing."""
        if not self or not self._gauge:
            return
        if total <= 0:
            self._gauge.Pulse()
            return
        self._gauge.SetValue(min(_FULL, received * _FULL // total))

    def offer_close(self):
        """The update has failed: Cancel becomes Close, which is all there is
        left to do. Shown and focused again when `nothing_left_to_do` has
        already taken it away, which only a launch that fails does.

        THE BAR STAYS AT WHATEVER IT REACHED. Switching it to indeterminate
        once the bytes are in swallows the final reading, so the user hears
        99 per cent and then nothing."""
        if not self or self._button is None:
            return
        self._downloading = False
        self._button.SetLabel("Close")
        self._button.Show()
        self.panel.Layout()
        self._button.SetFocus()

    def nothing_left_to_do(self):
        """Take every control away before the closing warning is said.

        A BUTTON UNDER "Claudio will now close" READS AS THE STEP THAT DOES
        IT, however its label is worded, and Space pressed on it while
        waiting is a press nobody meant. Focus goes to the panel itself:
        left on a hidden button it still takes Space."""
        if not self or self._button is None:
            return
        self._downloading = False
        self._button.Hide()
        if self._gauge is not None:
            self._gauge_label.Hide()
            self._gauge.Hide()
        self.panel.Layout()
        self.panel.SetFocusIgnoringChildren()

    # ---- the ways out ----------------------------------------------------

    def _on_button(self, _event):
        """Cancel while the download runs, dismiss once it cannot be. Both
        end the dialog; what differs is whether the work is stopped, and
        `cancelled` is what the download itself reads."""
        if self._downloading:
            self.cancelled = True
            self.EndModal(LATER)
            return
        self.EndModal(INSTALL)

    def _on_close(self, event):
        """The X, which reaches no button. A download in flight is cancelled
        rather than left running against a dialog that has gone."""
        if self._downloading:
            self.cancelled = True
        event.Skip()
