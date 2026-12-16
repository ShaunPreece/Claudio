"""Command and the key left of Z, on a Mac: the next Claudio window, and with
Shift the previous one, as macOS's own "Move focus to next window" does in
an app with several. Each Claudio window is a process of its own, so to
macOS every one is an app with a single window, and its shortcut has nothing
to move to.

THE SHORTCUT REACHES THE WINDOW'S KEY HOOK as an ordinary key press, so it is
matched there, BY THE PHYSICAL KEY: the character it types depends on the
keyboard layout, a section sign on some and a backtick on others.

The windows are in the order their processes started, so pressing it again
and again goes round them all.
"""

import os

import wx

import features
import foreground
import launcher
import peers
from applog import log
from ui.worker import run_off_ui


# kVK_ANSI_Grave and kVK_ISO_Section: the key left of Z on an ANSI and on an
# ISO keyboard, between them the key macOS's shortcut is set on.
_KEYS = (50, 10)

NO_OTHER = "No other Claudio window is open."


def watch(frame):
    """Cycle from `frame`, a project window with a `transcript`, where the
    system has the shortcut (`features.WINDOW_CYCLING`)."""
    if features.WINDOW_CYCLING:
        frame.Bind(wx.EVT_CHAR_HOOK, lambda event: _on_key(frame, event))


def _on_key(frame, event):
    if (event.CmdDown() and not event.RawControlDown()
            and not event.AltDown() and event.GetRawKeyCode() in _KEYS):
        cycle(frame, backwards=event.ShiftDown())
        return
    event.Skip()


def cycle(frame, backwards=False):
    own = (os.getpid(), foreground.own_handle(frame))
    run_off_ui(lambda: _windows(own), lambda windows: _go(frame, own,
                                                          windows, backwards),
               lambda exc: log(f"window cycle: not listed: {exc!r}"),
               owner=frame, name="window-cycle")


def _windows(own):
    """(pid, handle) for every project window, this one included, in the
    order their processes started. Off the GUI thread: a window that does
    not answer holds its pipe for seconds."""
    found = {own}
    for pid in peers.find():
        for window in peers.windows(pid) or ():
            found.add((pid, window["hwnd"]))
    return sorted(found)


def next_window(windows, own, backwards=False):
    """The window after `own` in `windows`, going round, or None if it is
    the only one."""
    if len(windows) < 2 or own not in windows:
        return None
    step = -1 if backwards else 1
    return windows[(windows.index(own) + step) % len(windows)]


def _go(frame, own, windows, backwards):
    chosen = next_window(windows, own, backwards)
    if chosen is None:
        frame.transcript.announce(NO_OTHER)
        return
    pid, handle = chosen
    log(f"window cycle: to {pid} of {len(windows)} windows")

    # Handed the front first: since macOS 14 an app comes forward only when
    # the one in front yields to it.
    def bring():
        run_off_ui(lambda: foreground.bring_forward(handle), lambda _landed: None,
                   lambda exc: log(f"window cycle: not brought forward: "
                                   f"{exc!r}"),
                   name="window-cycle-front")

    launcher.grant_foreground(pid, bring)
