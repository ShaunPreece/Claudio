"""The box that opens when the user chooses Take over in a Self Drive dialog,
asking what Claude should do instead.

Accessibility notes:
  - A true modal: the run is stopped, the user has been pulled out of the
    target on purpose, and Tab must not leak out into a half-driven app.
  - Focus lands in the instruction box, and EVERYTHING the user needs is in
    that box's label: what the run was doing, the question, and how to send.
    Static text elsewhere in a dialog cannot be reached with Tab, and readers
    do not reliably announce it when the dialog opens.
"""

import threading
import time

import wx

import crash_log
import foreground
import launcher
from applog import log as _log
from ui.dark_mode import ThemedDialog
from ui.dialog_buttons import ok_cancel_row
from ui.window_chrome import focus_opening_field


class TakeOverDialog(ThemedDialog):
    """Asks what to do instead, while the run waits."""

    def __init__(self, parent, prompt):
        """`prompt` is the whole question, the request to type first, e.g.
        "Enter what you'd like me to do instead of: click Save."."""
        super().__init__(parent, title="Take over", style=wx.DEFAULT_DIALOG_STYLE)
        self.correction = ""

        panel = wx.Panel(self)
        outer = wx.BoxSizer(wx.VERTICAL)

        # The static text immediately before an edit box is what Windows
        # reports as the box's name, so this is read on landing in it.
        label = wx.StaticText(
            panel,
            label=(f"{prompt} Enter sends it, Shift+Enter starts a new "
                   f"line. Leave it empty to carry on."),
        )
        label.Wrap(self.FromDIP(440))
        outer.Add(label, 0, wx.ALL, 10)
        self.entry = wx.TextCtrl(panel, style=wx.TE_MULTILINE)
        self.entry.Bind(wx.EVT_KEY_DOWN, self._on_entry_key)
        outer.Add(self.entry, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 10)

        buttons = ok_cancel_row(panel)
        outer.Add(buttons, 0, wx.ALIGN_RIGHT | wx.ALL, 10)

        panel.SetSizer(outer)
        sizer = wx.BoxSizer(wx.VERTICAL)
        sizer.Add(panel, 1, wx.EXPAND)
        self.SetSizer(sizer)
        self.SetInitialSize(self.FromDIP(wx.Size(520, 380)))
        self.Bind(wx.EVT_BUTTON, self._on_ok, id=wx.ID_OK)
        # Once the dialog is up, so VoiceOver is in the box and not on the
        # label, where typed letters go to Quick Nav.
        wx.CallAfter(focus_opening_field, self.entry)

    def _on_entry_key(self, event):
        """Enter sends, as in the main message box. A multi-line box would
        otherwise take Enter as a new line and never reach the OK button."""
        if (event.GetKeyCode() in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER)
                and not event.ShiftDown()):
            self.correction = self.entry.GetValue().strip()
            self.EndModal(wx.ID_OK)
            return
        event.Skip()

    def _on_ok(self, event):
        self.correction = self.entry.GetValue().strip()
        event.Skip()

    def take_spoken(self, text):
        """Words said by voice while the box is open are the instruction,
        sent as if typed and Enter pressed. On the UI thread."""
        self.entry.SetValue(text)
        self.correction = text.strip()
        self.EndModal(wx.ID_OK)


# The box open now, for words said by voice while it is (`spoken_into`), and
# its handle, kept as it opens so any thread can compare against it.
_open_box = None
_open_handle = None


def box_handle():
    """The handle of the take over box open now, or None. Any thread."""
    return _open_handle


def spoken_into(text, cancel=False):
    """Fill the open box with `text` and send it, or with `cancel`, close it
    with no instruction. False if no box is open. Any thread."""
    if _open_box is None:
        return False

    def put():
        box = _open_box
        if not box or not box.IsModal():
            return
        if cancel:
            box.EndModal(wx.ID_CANCEL)
        else:
            box.take_spoken(text)

    wx.CallAfter(put)
    return True


def ask_take_over(parent, prompt):
    """Collect a correction, or "" if the user gave none.

    Called on the run's thread, and it BLOCKS that thread until the dialog
    closes, which is what makes take over a pause. The dialog itself is built
    on the UI thread.

    The front is claimed BEFORE the dialog exists (`launcher.claim_foreground`)
    because the app being driven holds it: the dialog then activates the
    ordinary way, and the screen reader reads the box it lands in.
    """
    result = {}
    done = threading.Event()

    def show():
        global _open_box, _open_handle
        try:
            dialog = TakeOverDialog(parent, prompt)
            opened = time.monotonic()
            _open_box, _open_handle = dialog, foreground.own_handle(dialog)
            try:
                answer = dialog.ShowModal()
            finally:
                _open_box = _open_handle = None
            _log(f"take over dialog: returned "
                 f"{'OK' if answer == wx.ID_OK else answer} after "
                 f"{time.monotonic() - opened:.1f}s")
            if answer == wx.ID_OK:
                result["text"] = dialog.correction
            dialog.Destroy()
        except Exception as exc:
            # Caught rather than left to crash_log's hook so that `finally`
            # frees the run, and the drive's own log shows where it stopped.
            _log(f"take over dialog failed: {type(exc).__name__}: {exc}")
            crash_log.record(exc, "Take over dialog")
        finally:
            done.set()

    launcher.claim_foreground()
    wx.CallAfter(show)
    done.wait()
    return result.get("text", "")
