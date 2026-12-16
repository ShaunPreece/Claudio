"""Waiting, on the GUI thread, for the user's screen reader to stop talking.

WHY ANYTHING WAITS FOR IT. A screen reader cuts off whatever it is saying
when the next thing arrives: a control renamed again, another window taking
focus. A caller that must have a sentence heard whole, as the update must
with its warning before Claudio closes itself, has to wait until the reader
has finished it.

No reader reports when it has finished speech it chose to say itself, so this
listens to the reader's own audio instead (`screen_reader_audio`) and polls on
a wx timer. A machine with no reader running makes no sound at all, so every
wait there is the shortest one its question allows rather than the cap.

ONE WAIT AT A TIME. A second `until` replaces whatever was pending and the
first callback is dropped. A caller that must not lose one, as the update's
stages must not, keeps its own queue and asks for the next wait only when
the last has finished.
"""

import time

import wx

import screen_reader_audio


POLL_MS = 100

# The longest a wait is held before it carries on regardless. Only a meter
# that never reads silence reaches this: a reader left reading something else,
# or sound from a process wrongly taken for one.
LONGEST_SECONDS = 8


class ReaderWait:
    """One per window. The listener is opened on the first wait and let go
    when there is nothing left to wait for, so no window polls the audio
    system for its whole life."""

    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._listener = None
        self._timer = None
        self._pending = None

    def until(self, settled, then, longest=LONGEST_SECONDS):
        """Call `then` once `settled(listener, now)` is true, or after
        `longest`. `settled` is `screen_reader_audio.has_been_spoken`, or any
        other question asked of the listener."""
        self._stop_timer()
        if self._listener is None:
            self._listener = screen_reader_audio.listener()
            self._listener.start()
        self._pending = (settled, then, self._clock(), longest)
        self._timer = wx.CallLater(POLL_MS, self._tick)

    def close(self):
        """Stop waiting and let the listener go. Called as the window closes;
        anything pending is dropped, since what it had to say was for a window
        that has gone."""
        self._stop_timer()
        self._pending = None
        if self._listener is not None:
            self._listener.stop()
            self._listener = None

    def _stop_timer(self):
        if self._timer is not None:
            self._timer.Stop()
            self._timer = None

    def _tick(self):
        self._timer = None
        if self._pending is None:
            return
        settled, then, began, longest = self._pending
        now = self._clock()
        if now - began < longest and not settled(self._listener, now):
            self._timer = wx.CallLater(POLL_MS, self._tick)
            return
        self._pending = None
        then()
        if self._pending is None:
            # Nothing asked for another wait from inside that callback, so
            # the meter has nothing left to answer.
            self.close()
