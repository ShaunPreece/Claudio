"""The dialog every Self Drive decision is made in: a step waiting for the
user's answer, or a drive the user's own keyboard or mouse has paused.

Accessibility notes:
  - THE TEXT IS STATIC TEXT, DIRECT CHILDREN OF THE DIALOG (`add_paragraphs`),
    read with the title as the dialog opens, and focus lands on Continue, the
    first button and the default. Nothing is focused from the constructor.
  - MODELESS AND UNOWNED, so it has its own entry in Alt+Tab and the taskbar.
    A dialog owned by a Claudio frame would be reached only through that
    frame, and a modal one would freeze the conversation, which the user may
    want to read before answering.
  - IT TAKES THE FRONT BEFORE IT EXISTS (`launcher.claim_foreground`), so it
    activates the ordinary way and every screen reader reads it. A window
    forced to the front after it is shown is not announced: its focus event
    came while it was behind. When the claim fails the dialog is forced
    forward and then opened again, the copy activating normally now that
    Claudio holds the front.
"""

import threading

import wx

import foreground
import launcher
from applog import log as _log
from selfdrive import choices
from ui.dark_mode import ThemedDialog
from ui.paragraphs import add_paragraphs
from ui.window_chrome import show_dialog, start_on


_WRAP_DIP = 460
# How long after opening the log says where the keyboard landed: long enough
# for the system to have moved the front, which it does asynchronously.
_LANDED_AFTER_MS = 500
# How long a spoken answer waits for the UI thread to press the button.
_ANSWER_WITHIN_S = 5.0

# (label, answer). Continue first: it is where focus lands.
_STEP_BUTTONS = (("&Continue", choices.CONTINUE),
                 ("&Skip", choices.SKIP),
                 ("&Take over", choices.TAKE_OVER),
                 ("Sto&p drive", choices.ABORT))
_PAUSE_BUTTONS = (("&Continue", choices.CONTINUE),
                  ("&Take over", choices.TAKE_OVER),
                  ("Sto&p drive", choices.ABORT))

STEP_TITLE = "Self Drive"
PAUSE_TITLE = "Self Drive paused"


class DriveDialog(ThemedDialog):
    """One decision, passed on once through `choose`.

    `escape` is the answer Escape and closing the window give: Continue for a
    pause, which only lets Claude look again, and Skip for a step, which may
    be one that cannot be undone.
    """

    def __init__(self, title, text, buttons, escape, choose):
        # No parent and DIALOG_NO_PARENT: wx otherwise makes the app's top
        # window the owner, which takes it out of Alt+Tab.
        super().__init__(None, title=title,
                         style=wx.DEFAULT_DIALOG_STYLE | wx.DIALOG_NO_PARENT)
        self._choose = choose
        self._escape = escape
        self._chosen = False
        self.spec = (title, text, buttons, escape)

        outer = wx.BoxSizer(wx.VERTICAL)
        # One paragraph per line, so each is heard as its own sentence.
        add_paragraphs(self, outer, "\n\n".join(text.splitlines()),
                       wrap_dip=_WRAP_DIP, border=10)
        outer.AddStretchSpacer()
        row = wx.BoxSizer(wx.HORIZONTAL)
        self.buttons = {}
        for label, action in buttons:
            button = wx.Button(self, label=label)
            button.Bind(wx.EVT_BUTTON,
                        lambda _event, action=action: self.answer(action))
            row.Add(button, 0, wx.ALL, 5)
            self.buttons[action] = button
        self.continue_button = self.buttons[choices.CONTINUE]
        self.continue_button.SetDefault()
        start_on(self.continue_button)
        outer.Add(row, 0, wx.ALIGN_RIGHT | wx.ALL, 5)
        self.SetSizer(outer)
        self.Fit()
        self.SetEscapeId(wx.ID_NONE)
        self.Bind(wx.EVT_CHAR_HOOK, self._on_key)
        self.Bind(wx.EVT_CLOSE, lambda _event: self.answer(self._escape))

    def _on_key(self, event):
        key = event.GetKeyCode()
        if key == wx.WXK_ESCAPE:
            self.answer(self._escape)
            return
        if key in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER):
            # Return presses the focused button, as on Windows. macOS gives
            # Return to the default button wherever focus is, so Take over
            # reached by Tab would answer Continue.
            focused = wx.Window.FindFocus()
            for action, button in self.buttons.items():
                if focused is button:
                    self.answer(action)
                    return
        event.Skip()

    def answer(self, action, spoken=False):
        """Pass the choice on once, then close."""
        if self._chosen:
            return
        self._chosen = True
        _log(f"drive dialog: chose {action}{' by voice' if spoken else ''}")
        try:
            self._choose(action)
        except Exception as exc:
            _log(f"drive dialog: choice failed: {type(exc).__name__}: {exc}")
        self.Destroy()


class DriveWindow:
    """Opens and closes the decision dialog from any thread, as `Run`
    expects of its `window`. One dialog at a time: opening another closes
    the first without answering it."""

    def __init__(self):
        self._dialog = None
        # The open dialog's handle, for `owns`.
        self._handle = None

    def ask(self, text, choose):
        """A step waiting for the user's answer."""
        self._open((STEP_TITLE, text, _STEP_BUTTONS, choices.SKIP), choose)

    def pause(self, text, choose):
        """A drive the user's own input has paused."""
        self._open((PAUSE_TITLE, text, _PAUSE_BUTTONS, choices.CONTINUE),
                   choose)

    def answer(self, action):
        """Press `action`'s button in the dialog open now, for an answer
        given by voice. True if one was open to take it. Not on the UI
        thread, which it waits for."""
        done = threading.Event()
        taken = []

        def press():
            dialog = self._dialog
            if dialog and not dialog._chosen and action in dialog.buttons:
                dialog.answer(action, spoken=True)
                taken.append(True)
            done.set()

        wx.CallAfter(press)
        if not done.wait(_ANSWER_WITHIN_S):
            _log(f"drive dialog: a spoken {action} was not taken in time")
            return False
        if not taken:
            _log(f"drive dialog: no dialog open for a spoken {action}")
        return bool(taken)

    def owns(self, hwnd):
        """Whether `hwnd` is the dialog open now. Any thread, so it reads the
        handle kept as the dialog opened rather than asking the dialog."""
        return self._handle is not None and self._handle == hwnd

    def close(self):
        wx.CallAfter(self._close)

    def _open(self, spec, choose):
        _log(f"drive dialog: {spec[0]} opens with "
             f"{' / '.join(spec[1].splitlines())}")
        # Off the UI thread: it waits for the system to give this process the
        # front.
        launcher.claim_foreground()
        wx.CallAfter(self._show, spec, choose)

    def _show(self, spec, choose, again=False):
        try:
            self._close()
            dialog = self._dialog = DriveDialog(*spec, choose)
            self._handle = foreground.own_handle(dialog)
            dialog.Bind(wx.EVT_WINDOW_DESTROY, self._on_destroyed)
            dialog.prepare()
            show_dialog(dialog)
            foreground.activate(dialog)
            wx.CallLater(_LANDED_AFTER_MS, _log_landing, dialog)
            if self._in_front(dialog) or again:
                return
            _log("drive dialog: opened behind, forcing it forward")
            threading.Thread(target=self._forward, args=(dialog, choose),
                             name="selfdrive-dialog-forward",
                             daemon=True).start()
        except Exception as exc:
            # Runs from CallAfter, where an exception is otherwise lost.
            _log(f"drive dialog failed: {type(exc).__name__}: {exc}")

    @staticmethod
    def _in_front(dialog):
        front = foreground.front_window()
        return front is not None and front[0] == foreground.own_handle(dialog)

    def _forward(self, dialog, choose):
        """Force the dialog forward, then open it again: the copy activates
        while Claudio holds the front, so it is read in full."""
        if foreground.bring_own_forward(dialog):
            _log("drive dialog: came forward")
            wx.CallAfter(self._reopen, dialog, choose)
        else:
            _log("drive dialog: could not come forward")

    def _reopen(self, dialog, choose):
        if dialog and dialog is self._dialog and not dialog._chosen:
            self._show(dialog.spec, choose, again=True)

    def _close(self):
        dialog, self._dialog = self._dialog, None
        self._handle = None
        # Falsy once destroyed: a button press destroys it before the run's
        # close arrives.
        if dialog:
            dialog._chosen = True
            dialog.Destroy()

    def _on_destroyed(self, event):
        if event.GetEventObject() is self._dialog:
            self._dialog = None
            self._handle = None
        event.Skip()


def _log_landing(dialog):
    """Log whether the dialog holds the keyboard: Claudio in front and focus
    on one of its controls. A dialog shown behind the app being driven
    leaves the user typing into that app, which nothing else reveals."""
    if not dialog or dialog._chosen:
        return
    front = foreground.front_window()
    if front is None or front[0] != foreground.own_handle(dialog):
        name = front[2] if front is not None else "nothing"
        _log(f"drive dialog: NOT in front, the keyboard is in {name!r}")
        return
    focused = wx.Window.FindFocus()
    label = focused.GetLabel() if focused else ""
    where = (f"on {label.replace('&', '')!r}" if label
             else "on no control of it")
    _log(f"drive dialog: in front, the keyboard {where}")
