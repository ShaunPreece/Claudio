"""Telling the screen reader again where focus is, after the system has
reported another window taking the front once this app's window had it.

Alt+Tab back to a Claudio window can deliver the Task Switching window's
foreground event AFTER the Claudio window's own foreground and focus events.
NVDA then takes the switcher, which is already gone, as the front window and
falls back to the Claudio window's pane: keys still work, and nothing they do
is read. A fresh focus event on the focused control, once the stray event
has passed, gives the reader its focus back. NVDA ignores a focus event for
the object it already has, so when it was not misled this says nothing.

The platform supplies:
  - `watch_stray_foreground(on_stray)`: from now on, call `on_stray`, on
    another thread, whenever another process's window is reported taking
    the front while a window of this process holds it.
  - `tell_focus(window)`: raise the event the system raises when the wx
    window `window` gains focus, without moving focus.
"""

import sys

import wx

from applog import log


if sys.platform == "win32":
    from win.focus_resync import tell_focus, watch_stray_foreground
elif sys.platform == "darwin":
    from mac.focus_resync import tell_focus, watch_stray_foreground
else:
    raise ImportError(f"No focus resync for {sys.platform}: the Windows one "
                      "is win/focus_resync.py")


# Long enough that the focus event reaches the reader after it has handled
# the stray foreground event rather than in the same batch: a focus event
# 16 ms after the stray one was not enough. A margin, not a measurement.
RESYNC_DELAY_MS = 150

_timer = None


def start():
    """Watch for stray foreground events for the life of the process. Call
    once, on the UI thread, after the wx.App exists."""
    watch_stray_foreground(lambda: wx.CallAfter(_after_stray))


def _after_stray():
    global _timer
    # The switcher can send several in a row; the delay runs from the last.
    if _timer is not None and _timer.IsRunning():
        _timer.Start(RESYNC_DELAY_MS)
    else:
        _timer = wx.CallLater(RESYNC_DELAY_MS, _resync)


def _resync():
    focus = wx.Window.FindFocus()
    if focus is None or not focus.GetTopLevelParent().IsActive():
        return
    tell_focus(focus)
    log(f"stray foreground: focus raised again on {focus.GetName()!r}",
        name="focus")
