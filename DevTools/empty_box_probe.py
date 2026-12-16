"""What VoiceOver says when a fresh, empty box takes the focused message box's
place, as `chat_control.empty_sent` does after a send, with the fresh box
labelled before it takes focus or 100, 300 or 500 ms after (`ROUNDS`), the
comparison `chat_control._LABEL_AFTER_MS` rests on.

A window with a focused multiline box. Each round fills the box, waits,
replaces it, reads back the new box's label and types into it, printing the
time of each step to compare with DevTools/voiceover_listen.py.

Run: .venv/bin/python DevTools/empty_box_probe.py
"""

import os
import sys
from datetime import datetime

import wx


sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "Project"))
from mac import chat_control


def _stamp(what):
    print(datetime.now().strftime("%H:%M:%S.%f")[:-3], what, flush=True)


def _fresh_box(label_after_ms):
    """A new, empty box takes the old one's place and focus, and the old one
    is destroyed, so VoiceOver has no text of the box it is on to read back.
    The new box is given its label `label_after_ms` after it takes focus, or
    before it does when that is None."""
    from mac import control_names

    def empty(holder):
        old = holder[0]
        parent = old.GetParent()
        chat_control._text_view(old).setAccessibilityElement_(False)
        new = wx.TextCtrl(parent, style=wx.TE_MULTILINE)
        if label_after_ms is None:
            control_names._name(new, "Message:")
        parent.GetSizer().Replace(old, new)
        parent.Layout()
        new.SetFocus()
        old.Destroy()
        holder[0] = new
        if label_after_ms is not None:
            wx.CallLater(label_after_ms, control_names._name, new, "Message:")
    return empty


ROUNDS = [("labelled before focus", _fresh_box(None)),
          ("labelled 100 ms after", _fresh_box(100)),
          ("labelled 300 ms after", _fresh_box(300)),
          ("labelled 500 ms after", _fresh_box(500))]


def main():
    app = wx.App()
    frame = wx.Frame(None, title="Empty box probe", size=(500, 300))
    from mac import control_names
    label = wx.StaticText(frame, label="Message:")
    holder = [wx.TextCtrl(frame, style=wx.TE_MULTILINE)]
    control_names._name(holder[0], "Message:")
    sizer = wx.BoxSizer(wx.VERTICAL)
    sizer.Add(label, 0)
    sizer.Add(holder[0], 1, wx.EXPAND)
    frame.SetSizer(sizer)
    frame.Show()
    from AppKit import NSApplication
    NSApplication.sharedApplication().activateIgnoringOtherApps_(True)
    holder[0].SetFocus()

    steps = []
    for label, empty in ROUNDS:
        text = f"probe sentence, {label}"
        steps.append((3000, lambda t=text: (_stamp(f"fill: {t}"),
                                            holder[0].ChangeValue(t),
                                            holder[0].SetInsertionPointEnd())))
        steps.append((4000, lambda name=label, e=empty: (
            _stamp(f"empty: {name}"), e(holder))))
        steps.append((2500, lambda: _stamp("label: " + str(
            chat_control._text_view(holder[0]).accessibilityLabel()))))
        for letter in "hi":
            steps.append((2000, lambda c=letter: (
                _stamp(f"type: {c}"),
                chat_control._text_view(holder[0]).insertText_(c))))
    steps.append((5000, lambda: (_stamp("done"), frame.Close())))

    def run(index=0):
        if index < len(steps):
            delay, action = steps[index]
            wx.CallLater(delay, lambda: (action(), run(index + 1)))

    run()
    app.MainLoop()


if __name__ == "__main__":
    main()
