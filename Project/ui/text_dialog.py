"""A modal holding one read-only, multiline text box, used for anything too long
for a message box: a message box is read once with no way back to a line,
while a text box can be arrowed through, read with say-all and searched with
the screen reader's find.

Focus starts at the top of the text, so the first line is what is announced on
open: put the one fact most worth hearing there. Say-all reads the rest. Do not
select all or move the body into the dialog's own text to have it read whole.
A dialog opening is the only event that reads a block of text, so a result
gets a modal of its own rather than a dialog that swaps its text. A single
button is both the default and the Escape action; with two, Escape is the
wx.ID_CANCEL one.

NOTHING HERE CALLS SetFocus, AND NOTHING MAY PUT IT BACK. Windows gives a
dialog's keyboard focus to its first tab stop as it activates, which is this
text box, and that one event is what a screen reader reads the body out from.
Focusing it from the constructor as well, before the dialog is shown, raises a
SECOND focus event the moment it activates: the body is then read twice, and
the second reading is a focus on a multi-line edit, which is the caret LINE
rather than the block, so it comes out as half a sentence. The text box
being the first focusable control is therefore load-bearing; see
tests/test_text_dialog.py, and DevTools/dialog_events_probe.py for the
events a dialog really raises.

THE PIECES ARE KEPT AS ATTRIBUTES rather than built as locals, so a subclass
can hide this view and put another one in its place without rebuilding the
dialog. `AppUpdateDialog` does exactly that: closing a dialog and opening a
second one is two arrivals to follow for one piece of work.
"""

import wx

from ui import announce
from ui.dark_mode import ThemedDialog


CLOSE_ONLY = ((wx.ID_OK, "&Close"),)


class TextDialog(ThemedDialog):
    def __init__(self, parent, title, heading, label, text, size,
                 buttons=CLOSE_ONLY, wrap=True, rich=False):
        super().__init__(
            parent, title=title,
            style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER,
        )

        self.panel = wx.Panel(self)
        self.sizer = wx.BoxSizer(wx.VERTICAL)

        self.heading = wx.StaticText(self.panel, label=heading)
        self.sizer.Add(self.heading, 0, wx.ALL, 10)
        self.label = wx.StaticText(self.panel, label=label)
        self.sizer.Add(self.label, 0, wx.LEFT | wx.RIGHT, 10)

        style = wx.TE_MULTILINE | wx.TE_READONLY
        if not wrap:
            style |= wx.TE_DONTWRAP
        if rich:
            style |= wx.TE_RICH2
        self.text = wx.TextCtrl(self.panel, value=text, style=style)
        self.sizer.Add(self.text, 1, wx.EXPAND | wx.ALL, 10)

        # Wrapping, so a Mac's wider buttons go on to a second line rather
        # than squeeze the last one.
        self.button_row = wx.WrapSizer(wx.HORIZONTAL)
        self.button_row.AddStretchSpacer()
        for i, (button_id, button_label) in enumerate(buttons):
            button = wx.Button(self.panel, button_id, button_label)
            if i == 0:
                button.SetDefault()
            self.button_row.Add(button, 0, wx.ALL, 5)
        self.sizer.Add(self.button_row, 0, wx.EXPAND)

        self.panel.SetSizer(self.sizer)
        self.SetInitialSize(self.FromDIP(wx.Size(*size)))
        self.wrap_heading()
        self.CentreOnParent()

        if len(buttons) == 1:
            self.SetEscapeId(buttons[0][0])
        # Bound before any subclass binds its own buttons, so a subclass
        # handler that does not Skip (Install, Update now) still wins.
        self.Bind(wx.EVT_BUTTON, self._on_any_button)

        # The caret, so the reading starts at the first line. The FOCUS is
        # left to the dialog's own activation: see the note at the top.
        self.text.SetInsertionPoint(0)

    def wrap_heading(self):
        """Wrap the heading to the dialog's width, inside its 10 pixel
        borders, so a long one is never cut off at the edge. Call again after
        changing the heading."""
        self.heading.Wrap(self.GetClientSize().width - 20)
        self.panel.Layout()

    def _on_any_button(self, event):
        """wx ends a modal dialog by itself only for the affirmative id, the
        escape id and wx.ID_CANCEL; a button with any other id (Skip this
        version, Decline, Always) is otherwise dead. Ends the modal with that
        button's id, and leaves wx's own three alone so their return codes
        are unchanged (the escape id returns wx.ID_CANCEL)."""
        button_id = event.GetId()
        if (not self.IsModal()
                or button_id in (self.GetAffirmativeId(), self.GetEscapeId(),
                                 wx.ID_CANCEL)):
            event.Skip()
            return
        self.EndModal(button_id)


class VoicedTextDialog(TextDialog):
    """A TextDialog that can speak while it is open, for one whose view
    changes after it has been read.

    A native dialog has no live region, and a UIA notification raised on a
    host provider is heard by nobody, so lines are raised on a provider of
    our own (`announce`), served from a one-pixel static that takes no Tab
    stop. A sentence put in a button's name instead is followed by "button"
    and reads as something to press."""

    # Names the kind of line, so a reader that sorts notifications can tell
    # them apart.
    activity = "dialog"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._notifier = announce.sink(self.panel, self.sizer, self.GetTitle())

    def say(self, sentence, processing=announce.ALL):
        """Hand a line to the screen reader. ALL queues it behind whatever is
        being read rather than cutting it off."""
        if self:
            self._notifier.say(sentence, processing, self.activity)

