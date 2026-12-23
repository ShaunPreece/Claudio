"""The lines an open dialog says, one at a time, each heard out before the next.

A QUEUE rather than a set of calls: a line handed over while the reader is
still on the last one cuts it off mid-word, and can lose it entirely. A change
to the dialog's controls is queued the same way, because moving focus is
announced too, and a line raised on top of that announcement is cut off by it.
A line is taken as heard once `screen_reader_audio.has_been_spoken` says so.
"""

import time

import screen_reader_audio
from ui.reader_wait import ReaderWait


# The longest any one line holds the queue, whatever the reader is doing.
# Longer than `reader_wait`'s own cap, because these lines are long and a
# warning cut short is the fault this queue exists to remove.
LONGEST_LINE_SECONDS = 20

# How often slow work with no measured progress says it is still going. The
# first lands before the user decides the app has hung. The user guide quotes
# this figure.
STILL_EVERY_SECONDS = 20


def still_line(doing, started):
    """The spoken "still going" line for work called `doing` ("installing"),
    begun at `started` by the monotonic clock. The count in seconds is what
    shows the app is still counting rather than stuck."""
    waited = int(time.monotonic() - started)
    return f"Still {doing}. {waited} seconds so far."


class SpokenSteps:
    """`target` returns the dialog being spoken through, or None once it has
    closed. The dialog needs a `say(sentence)`."""

    def __init__(self, target):
        self._target = target
        self._steps = []
        self._speaking = False
        # What follows the line being read, once it has been heard.
        self._after = None
        self._waiting = ReaderWait()

    def say(self, sentence, then=None, kind=None):
        """Put a line in front of the screen reader, and call `then` once it
        has been read out. A line with a `kind` replaces any line of that
        kind still waiting, so a reading that is out of date is never heard;
        it takes no `then`, which a replaced line would never call."""
        if kind is not None:
            assert then is None
            self.drop(kind)
        self._queue(lambda dialog: dialog.say(sentence), then, kind)

    def change(self, show, then=None):
        """`show` does something to the dialog that the reader will say, and
        the next step waits until it has been said."""
        self._queue(show, then, None)

    def drop(self, kind):
        """Forget the lines of `kind` still waiting. The one being read, if
        any, is heard out."""
        self._steps = [step for step in self._steps if step[2] != kind]

    def _queue(self, show, then, kind):
        self._steps.append((show, then, kind))
        self._next()

    def finish(self):
        """The dialog has closed, so nothing more can be said in it: do now
        what was waiting on its lines, `_next` running through the rest at
        once with no dialog. Left to wait, those steps would run against the
        next dialog to open."""
        if self._speaking:
            self._waiting.close()
            self._heard()

    def close(self):
        """Drop everything pending. For a window that is closing: whatever was
        still to be said was for it."""
        self._steps = []
        self._speaking = False
        self._waiting.close()

    def _next(self):
        if self._speaking or not self._steps:
            return
        show, then, _kind = self._steps.pop(0)
        dialog = self._target()
        if dialog is None:
            # Nothing was said, so there is nothing to wait for. Only a dialog
            # the user has already closed reaches this.
            if then is not None:
                then()
            self._next()
            return
        show(dialog)
        said_at = time.monotonic()
        self._speaking = True
        self._after = then
        self._waiting.until(
            lambda listener, now: screen_reader_audio.has_been_spoken(
                listener, said_at, now),
            then=self._heard,
            longest=LONGEST_LINE_SECONDS)

    def _heard(self):
        self._speaking = False
        then, self._after = self._after, None
        if then is not None:
            then()
        self._next()
