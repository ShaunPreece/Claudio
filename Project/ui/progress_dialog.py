"""One long piece of work in a window that stays up until it ends: the status,
a progress bar, and the buttons for what can be done about it.

THE HEADING IS STATIC TEXT, read in full as the window opens. A read-only
text box is read as its label and first line, so an opening sentence put
there is barely heard.

THE STATUS IS A READ-ONLY TEXT BOX, AND IT MUST STAY ONE. Work that cannot be
stopped shows no button, and a dialog whose panel then holds nothing that
takes focus hangs on the next Tab or arrow key: Windows' own search for the
next control (`GetNextDlgTabItem`, reached through IsDialogMessage) loops
forever inside a WS_EX_CONTROLPARENT panel with no tab stop. The text box is
that tab stop. It holds the last line said, so it can be read again.

THE WORK IS NEVER HANDED BACK TO THE CONVERSATION WHILE IT RUNS. A window that
closes and lets the work carry on behind it leaves the user in a window with
nothing to do yet, and the work's news then lands on top of whatever the
screen reader is reading there.

Lines are spoken through `announce` (see `text_dialog.VoicedTextDialog`) and
queued through `SpokenSteps`, so a focus move and the line after it are heard
in order. The bar is a native gauge, which reports itself to every screen
reader; its accessible name is the static text created just before it.
"""

import threading
import time

import wx

import sounds
from ui import announce
from ui.dark_mode import ThemedDialog
from ui.paragraphs import set_wrapped
from ui.spoken_steps import STILL_EVERY_SECONDS, SpokenSteps, still_line


# The bar's whole range, in percent.
_FULL = 100

# Between the tick-tocks under that work (`sounds.play_clock`), so between the
# spoken lines the window is heard to be alive.
_BEAT_SECONDS = 1

_WIDTH_DIP = 460

# The `SpokenSteps` kind of a line that reports how far the work has got.
# Work can outrun the reader, so each replaces the one still waiting.
_READING = "reading"


class ProgressDialog(ThemedDialog):
    """`start(dialog)` begins the work, off the GUI thread, and later calls
    `progress` and `finish` on it. It is called once the window is up, and
    again for Try again. A worker watches `dialog.stop`, an Event, and calls
    no method of the dialog: a wx method called on a destroyed window raises.

    `cancel_label` is the button shown while the work runs, or None for work
    that is unsafe to stop part way: then there is no button and the window
    cannot be closed until `finish`. `still` names the work, as in
    "installing", for a spoken "Still installing. 40 seconds so far." while
    there is no measured progress to report.

    `ShowModal` returns wx.ID_OK once finished, wx.ID_CANCEL if cancelled."""

    def __init__(self, parent, title, heading, bar_label, start,
                 cancel_label=None, still=None):
        super().__init__(parent, title=title)
        self.stop = threading.Event()
        self.running = True
        self._start = start
        self._opening = (title, heading)
        self._cancel_label = cancel_label
        self._still = still
        self._started = time.monotonic()
        self._quarters = 0

        self.panel = wx.Panel(self)
        self.sizer = wx.BoxSizer(wx.VERTICAL)
        self.heading = wx.StaticText(self.panel, label=heading)
        self.heading.Wrap(self.FromDIP(_WIDTH_DIP))
        self.sizer.Add(self.heading, 0, wx.LEFT | wx.RIGHT | wx.TOP, 12)
        # The label names the box for screen readers; SetName never reaches
        # one.
        self.sizer.Add(wx.StaticText(self.panel, label="&Status:"), 0,
                       wx.LEFT | wx.RIGHT | wx.TOP, 12)
        self.status = wx.TextCtrl(
            self.panel, value="Starting.",
            size=self.FromDIP(wx.Size(_WIDTH_DIP, 48)),
            style=wx.TE_MULTILINE | wx.TE_READONLY | wx.TE_NO_VSCROLL)
        self.sizer.Add(self.status, 0, wx.EXPAND | wx.ALL, 12)
        self.sizer.Add(wx.StaticText(self.panel, label=bar_label), 0,
                       wx.LEFT | wx.RIGHT, 12)
        self.gauge = wx.Gauge(self.panel, range=_FULL)
        self.sizer.Add(self.gauge, 0, wx.EXPAND | wx.ALL, 12)

        row = wx.BoxSizer(wx.HORIZONTAL)
        row.AddStretchSpacer()
        # Ids of their own: a button with a standard id ends the modal by
        # itself, before Cancel can set `stop`.
        self.retry = wx.Button(self.panel, wx.ID_ANY, "&Try again")
        row.Add(self.retry, 0, wx.ALL, 5)
        self.button = wx.Button(self.panel, wx.ID_ANY, "&Continue")
        self.button.SetDefault()
        row.Add(self.button, 0, wx.ALL, 5)
        self.sizer.Add(row, 0, wx.EXPAND | wx.ALL, 7)

        self._notifier = announce.sink(self.panel, self.sizer, title,
                                         on_destroy=self._closing)
        self.steps = SpokenSteps(lambda: self if self else None)

        self._timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._say_still, self._timer)
        self._beat = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, lambda _event: sounds.play_clock(),
                  self._beat)
        self.Bind(wx.EVT_BUTTON, self._on_button, self.button)
        self.Bind(wx.EVT_BUTTON, self._on_retry, self.retry)
        # The title bar's X, which reaches no button.
        self.Bind(wx.EVT_CLOSE, self._on_close)

        self._show_running(focus=False)
        self.panel.SetSizer(self.sizer)
        self.sizer.SetSizeHints(self)
        self.SetMinSize(wx.Size(self.FromDIP(_WIDTH_DIP + 40), -1))
        self.Fit()
        self.CentreOnParent()
        # From the event loop, so the work begins once the window is up.
        wx.CallAfter(self._begin)

    # ---- what the work drives ----------------------------------------------

    def say(self, sentence):
        """For `SpokenSteps`, which queues it behind whatever is being read.
        Written to the status box as well, to be read again there, unless
        the box holds a finish's details."""
        if self:
            if not self._details:
                self.status.ChangeValue(sentence)
            self._notifier.say(sentence, announce.ALL, "progress")

    def progress(self, received, total):
        """Move the bar, and say each quarter as it passes. It stops at 99
        until `finish`: a download measured against an estimate can pass its
        total, and 100 percent heard before the work has ended is a promise
        the window then breaks."""
        if not self or not self.running or total <= 0:
            return
        percent = min(_FULL - 1, received * _FULL // total)
        self.gauge.SetValue(percent)
        quarters = percent // 25
        if quarters > self._quarters:
            self._quarters = quarters
            # One word: "per cent" is run together by some speech
            # engines into something like "percenter".
            self.steps.say(f"{quarters * 25} percent.", kind=_READING)

    def finish(self, title, heading, button_label, complete, retry=False,
               details="", retry_heading=""):
        """The work is over: the outcome replaces the status, and the
        buttons are the way on. `complete` fills the bar; a failure leaves it
        where it stopped, so its last reading is not swallowed. `retry`
        offers Try again, and takes the focus. `retry_heading` is what that
        attempt opens with, where it differs from this one. `details` goes in
        the status box in place of the heading, to be read there and never
        spoken."""
        if not self:
            return
        if retry_heading:
            self._opening = (self._opening[0], retry_heading)
        self.running = False
        self._timer.Stop()
        self._beat.Stop()
        # Set now, not in `show`: the heading is said after `show` runs, and
        # saying it writes the status box.
        self._details = details

        def show(dialog):
            dialog.SetTitle(title)
            dialog._set_heading(heading)
            dialog.status.ChangeValue(details or heading)
            if complete:
                dialog.gauge.SetValue(_FULL)
            dialog.retry.Show(retry)
            dialog.button.SetLabel(button_label)
            dialog.button.Show()
            dialog.SetEscapeId(dialog.button.GetId())
            dialog.panel.Layout()
            dialog.Fit()
            # Before the outcome is said: the reader's announcement of the
            # focused button would otherwise cut it off.
            (dialog.retry if retry else dialog.button).SetFocus()

        # A reading still waiting is out of date once the outcome is known.
        self.steps.drop(_READING)
        self.steps.change(show)
        self.steps.say(heading)

    # ---- inside ------------------------------------------------------------

    def _begin(self):
        if self:
            self._start(self)

    def _show_running(self, focus):
        """No Try again, and Cancel or nothing. A hidden button that keeps
        the focus still takes Space, so focus goes to Cancel or the status."""
        self.running = True
        self._details = ""
        self._started = time.monotonic()
        self._quarters = 0
        self.retry.Hide()
        if self._cancel_label:
            self.button.SetLabel(self._cancel_label)
            self.button.Show()
            self.SetEscapeId(self.button.GetId())
        else:
            self.button.Hide()
            self.SetEscapeId(wx.ID_NONE)
        if self._still:
            self.gauge.Pulse()
            self._timer.Start(STILL_EVERY_SECONDS * 1000)
            self._beat.Start(_BEAT_SECONDS * 1000)
        else:
            self.gauge.SetValue(0)
        self.panel.Layout()
        if focus:
            if self._cancel_label:
                self.button.SetFocus()
            else:
                self.status.SetFocus()

    def _set_heading(self, heading):
        set_wrapped(self.heading, heading, self.FromDIP(_WIDTH_DIP))

    def _on_retry(self, _event):
        # Deferred: hiding the button being clicked from inside its own
        # handler is not safe.
        wx.CallAfter(self._again)

    def _again(self):
        if not self or self.running:
            return
        title, heading = self._opening
        self.stop = threading.Event()
        self.SetTitle(title)
        self._set_heading(heading)
        self.status.ChangeValue(heading)
        self._show_running(focus=True)
        self.steps.say(heading)
        self._start(self)

    def _on_button(self, _event):
        if self.running:
            self.stop.set()
            self.EndModal(wx.ID_CANCEL)
            return
        self.EndModal(wx.ID_OK)

    def _on_close(self, event):
        if self.running and not self._cancel_label and event.CanVeto():
            event.Veto()
            return
        if self.running:
            self.stop.set()
        event.Skip()

    def _say_still(self, _event):
        if self.running:
            self.steps.say(still_line(self._still, self._started),
                           kind=_READING)

    def _closing(self):
        self._timer.Stop()
        self._beat.Stop()
        self.steps.close()
