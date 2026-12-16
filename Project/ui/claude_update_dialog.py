"""Claude Code's update window: the check, its answer, and the update, in one
dialog that stays up until the work it holds has ended.

It opens on the check, titled CHECKING_TITLE, and the controller
(`ui.claude_updates`) moves it on: `offer` or `answer` when the check is in,
`start_running` and `show_running` while the update runs, and `finish`.

THE TITLE IS THE ANSWER, and the text under it the detail.

A NEW STAGE IS SAID, NOT RE-READ. A screen reader reads a dialog's text as it
opens and never again when it changes, so the controller says each stage
through `say`, queued by its `SpokenSteps` behind the focus move.

THE TEXT SITS STRAIGHT ON THE DIALOG, no wx.Panel: see `add_paragraphs`. The
speech sink is made at the first line said (`announce.late_sink`), so its
name is not read with the text as the window opens.

THERE IS ALWAYS A BUTTON TO LAND ON. Nothing can stop an update part way, so
while one runs the only button is Please wait, which says how long it has
been going. With nothing focusable a screen reader picks something of its
own, and a hidden button that keeps the focus still takes Space.

EACH STAGE LANDS ON A BUTTON OF ITS OWN: Cancel while checking, Please wait
while updating, and Cancel or Close for the answer. A screen reader announces
a button when focus moves to it, but only its new name when a focused
button's label changes, so one button relabelled from stage to stage is never
heard as a button.

AN OFFER LANDS ON CANCEL, which is also the default, so a hurried Enter
changes nothing: installing pauses Claude in every Claudio window.
"""

import wx

from ui import announce
from ui.dark_mode import ThemedDialog
from ui.paragraphs import set_wrapped


# Ids of their own: a standard id ends the modal by itself, before the
# handler can decide whether it should.
INSTALL = wx.NewIdRef()
DETAILS = wx.NewIdRef()
STOP = wx.NewIdRef()
CLOSE = wx.NewIdRef()
WAIT = wx.NewIdRef()

CHECKING_TITLE = "Checking for Claude Code update"
CHECKING = ("Checking for a Claude Code update. This can take a couple of "
            "minutes.")

_WRAP_DIP = 460


class ClaudeUpdateDialog(ThemedDialog):
    """`on_install` is called, one turn of the event loop after Install is
    pressed, with this dialog still up. `on_details` is called when Details
    is pressed, and `on_wait` when Please wait is."""

    activity = "update"

    def __init__(self, parent, on_install, on_details, on_wait):
        super().__init__(parent, title=CHECKING_TITLE,
                         style=wx.DEFAULT_DIALOG_STYLE)
        self._on_install = on_install
        self._on_details = on_details
        self._on_wait = on_wait
        self.running = False
        self._offer = None

        sizer = wx.BoxSizer(wx.VERTICAL)
        self.heading = wx.StaticText(self, label=CHECKING)
        sizer.Add(self.heading, 0, wx.ALL, 12)

        # Tab order is creation order: the action, then Details, then the
        # way out, of which one is shown at a time. Only what the stage needs
        # is shown.
        row = wx.BoxSizer(wx.HORIZONTAL)
        row.AddStretchSpacer()
        self.install_button = wx.Button(self, INSTALL, "&Install")
        self.details_button = wx.Button(self, DETAILS, "&Details")
        self.stop_button = wx.Button(self, STOP, "Cancel")
        self.close_button = wx.Button(self, CLOSE, "Cancel")
        self.wait_button = wx.Button(self, WAIT, "Please wait")
        self._exits = (self.stop_button, self.close_button, self.wait_button)
        for button in (self.install_button, self.details_button,
                       *self._exits):
            row.Add(button, 0, wx.ALL, 5)
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 7)
        for button in (self.install_button, self.details_button,
                       self.close_button, self.wait_button):
            button.Hide()
        self.stop_button.SetDefault()
        self.SetEscapeId(STOP)

        self._notifier = announce.late_sink(self, sizer, CHECKING_TITLE)
        self.SetSizer(sizer)
        self._set_text(CHECKING)
        self.CentreOnParent()

        self.Bind(wx.EVT_BUTTON, self._on_install_pressed, id=INSTALL)
        self.Bind(wx.EVT_BUTTON, lambda _event: self._on_details(),
                  id=DETAILS)
        self.Bind(wx.EVT_BUTTON, self._on_close_pressed, id=STOP)
        self.Bind(wx.EVT_BUTTON, self._on_close_pressed, id=CLOSE)
        self.Bind(wx.EVT_BUTTON, lambda _event: self._on_wait(), id=WAIT)
        # The title bar's X, which reaches no button.
        self.Bind(wx.EVT_CLOSE, self._on_close)

    def say(self, sentence):
        """For `SpokenSteps`, which queues it behind whatever is being
        read."""
        if self:
            self._notifier.say(sentence, announce.ALL, self.activity)

    # ---- the answer ---------------------------------------------------------

    def offer(self, title, text, install_label, details=False):
        """Something to install: `install_label` and Cancel, with focus on
        Cancel. `details` offers the installation report too."""
        self._offer = (title, text, install_label, details)
        self._show(title, text, install_label, details, "Cancel")

    def answer(self, title, text, details=False):
        """Nothing to install: Close, and Details when `details`."""
        self._offer = None
        self._show(title, text, None, details, "&Close")

    def back_to_offer(self):
        """The user turned the update down at a later question: the offer
        is put back as it was."""
        if self and self._offer:
            self.running = False
            self.offer(*self._offer)

    # ---- the update ---------------------------------------------------------

    def start_running(self, text):
        """The update has begun: Please wait is the only button, and the
        window cannot be closed."""
        if not self:
            return
        self.running = True
        self.install_button.Hide()
        self.details_button.Hide()
        self.SetEscapeId(wx.ID_NONE)
        self._set_text(text)
        self._land_on(self.wait_button)

    def show_running(self, text):
        """A new stage of the same update. Only the text changes, so
        nothing is announced: the caller says the stage."""
        if self:
            self._set_text(text)

    def finish(self, title, text, details=False):
        """The update is over, or never started: the outcome replaces the
        text and Close is the way out."""
        if self:
            self.running = False
            self.answer(title, text, details)

    # ---- inside -------------------------------------------------------------

    def _show(self, title, text, install_label, details, close_label):
        if not self:
            return
        self.SetTitle(title)
        self.install_button.Show(install_label is not None)
        if install_label is not None:
            self.install_button.SetLabel(install_label)
        self.details_button.Show(details)
        self.close_button.SetLabel(close_label)
        self.SetEscapeId(CLOSE)
        self._set_text(text)
        self._land_on(self.close_button)

    def _land_on(self, exit_button):
        """Show `exit_button` as the stage's way out, and focus it before the
        last stage's is hidden: hiding the focused button first would send
        focus somewhere else, which a screen reader would read."""
        exit_button.Show()
        exit_button.SetDefault()
        self.Layout()
        self.Fit()
        exit_button.SetFocus()
        for other in self._exits:
            if other is not exit_button:
                other.Hide()
        self.Layout()
        self.Fit()

    def _set_text(self, text):
        set_wrapped(self.heading, text, self.FromDIP(_WRAP_DIP))
        self.Layout()
        self.Fit()

    def _on_install_pressed(self, _event):
        """Deferred: hiding the button being clicked from inside its own
        handler is not safe."""
        wx.CallAfter(self._begin)

    def _begin(self):
        if self and not self.running:
            self._on_install()

    def _on_close_pressed(self, _event):
        self.EndModal(wx.ID_CANCEL)

    def _on_close(self, event):
        if self.running and event.CanVeto():
            event.Veto()
            return
        event.Skip()
