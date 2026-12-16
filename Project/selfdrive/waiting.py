"""Watching the target until it does something, for the `wait_for` tool.

A FIXED PAUSE IS WRONG IN BOTH DIRECTIONS. An app can take ten seconds or more
to report a failure, and a notice can vanish a few seconds after it appears, so
any single wait either misses the answer or sits there long after it came.
Repeated `look` calls cost a model round trip each and still guess at the gap.

The watch polls the same readings `read` gives, so "it appeared" means what a
`read` at that moment would have shown. Two things end any watch early, because
waiting on past either of them hides news:

  - A NEW WINDOW FROM THE TARGET'S PROCESS. An error dialog is a window of its
    own, outside the target's tree, so the text being waited for may be in it.
    An app opened from its tray icon also shows its window seconds after the
    press reported nothing.
  - THE WINDOW CLOSING OR A CONTROL NO LONGER READING AS ITSELF, which arrives
    as a ChannelError from the reading.

Pure apart from the callables it is given, so the logic is tested without a
window.
"""

import time

from .channel import ChannelError


# Between readings. A reading of a large web page takes seconds by itself, so
# this is the floor rather than the rate.
POLL = 0.5
DEFAULT_SECONDS = 20
LONGEST_SECONDS = 60

# How many changed lines a "the window changed" answer quotes, each way.
_QUOTED_LINES = 8


class Waited:
    """How a watch ended. `found` says what happened, or is None when time ran
    out. `heard` is everything else the target announced meanwhile: an
    announcement that ended the watch is quoted in `found` and not again."""

    __slots__ = ("found", "heard", "elapsed")

    def __init__(self, found, heard, elapsed):
        self.found = found
        self.heard = heard
        self.elapsed = elapsed


class TextShown:
    """Until a line containing `text` appears, or with `gone`, until none does.
    An announcement carrying the text counts as it appearing: a notification
    may say it without ever putting it on screen."""

    def __init__(self, lines, text, gone=False):
        self._lines = lines
        self._text = text
        self._needle = text.casefold()
        self._gone = gone

    def start(self):
        pass

    def check(self):
        matching = self._lines(self._text)
        if self._gone:
            return None if matching else f"no line says '{self._text}' any more"
        if matching:
            return "it appeared: " + "; ".join(matching[:_QUOTED_LINES])
        return None

    def heard(self, text):
        if self._gone or self._needle not in text.casefold():
            return None
        return f"the app announced it: '{text}'"

    def missed(self):
        if self._gone:
            return f"a line saying '{self._text}' is still there"
        return f"no line says '{self._text}'"


class LineChanged:
    """Until the lines containing `text` read differently from how they read
    now: a status line whose label stays put while its counts change. `look`
    does not number static text, so this is the only way to watch one."""

    def __init__(self, lines, text):
        self._lines = lines
        self._text = text
        self._before = None

    def start(self):
        self._before = self._lines(self._text)
        if not self._before:
            raise ChannelError(
                f"No line says '{self._text}' now, so there is nothing to "
                f"watch change. Read the window and use words from the line.")

    def check(self):
        now = self._lines(self._text)
        if now == self._before:
            return None
        if not now:
            return f"no line says '{self._text}' any more"
        return "the line changed. It now reads: " + "; ".join(
            now[:_QUOTED_LINES])

    def heard(self, text):
        return None

    def missed(self):
        return "the line still reads: " + "; ".join(
            self._before[:_QUOTED_LINES])


class FocusMoved:
    """Until keyboard focus is on a different control. Some apps signal that
    work has finished only by moving focus, such as to the top of a list once
    it has refreshed.

    `pressed` is the (control type, name) of a control the action pressed:
    see `_focus_news`."""

    def __init__(self, focus, pressed=None):
        self._focus = focus
        self._pressed = pressed
        self._before = None

    def start(self):
        self._before = self._focus()

    def check(self):
        return _focus_news(self._before, self._focus(), self._pressed)

    def heard(self, text):
        return None

    def missed(self):
        where = self._before.describe() if self._before else "where it was"
        return f"focus is still on {where}"


def _focus_news(before, now, pressed=None):
    """What a focus move says, or None if focus has not moved. Unknown either
    side is no evidence of a move.

    Focus arriving on the `pressed` control is not news: WinUI focuses a
    button as it is invoked, and the dialog the press opens takes focus a
    second or two later. Counted, it ends the wait before the dialog comes.
    """
    if before is None or now is None:
        return None
    if now.same_control(before) and now.value == before.value:
        return None
    if pressed is not None and now.is_on(pressed):
        return None
    return f"focus moved to {now.describe()}"


class ControlChanged:
    """Until a numbered control reads differently from how it reads now."""

    def __init__(self, read, number):
        self._read = read
        self._number = number
        self._before = None

    def start(self):
        self._before = self._read()

    def check(self):
        now = self._read()
        if now == self._before:
            return None
        return f"number {self._number} changed. It now reads:\n{now}"

    def heard(self, text):
        return None

    def missed(self):
        return f"number {self._number} still reads the same"


class AnythingChanged:
    """Until the words in the window change, focus moves, or the app announces
    anything.

    A window with a clock or a timer in it changes every second, and then this
    ends at once; the answer quotes what changed, so that is plain to see.
    """

    def __init__(self, lines, focus=lambda: None, pressed=None):
        self._lines = lines
        self._focus = focus
        self._pressed = pressed
        self._before = None
        self._focus_before = None

    def start(self):
        self._before = self._lines(None)
        self._focus_before = self._focus()

    def check(self):
        moved = _focus_news(self._focus_before, self._focus(), self._pressed)
        if moved:
            return moved
        now = self._lines(None)
        if now == self._before:
            return None
        was = set(self._before)
        is_now = set(now)
        new = [line for line in now if line not in was]
        gone = [line for line in self._before if line not in is_now]
        parts = []
        if new:
            parts.append("New: " + "; ".join(new[:_QUOTED_LINES]))
        if gone:
            parts.append("Gone: " + "; ".join(gone[:_QUOTED_LINES]))
        # The same lines in a new order, which a list being re-sorted does.
        return "the window changed. " + (". ".join(parts) or "Its lines moved.")

    def heard(self, text):
        return f"the app announced: '{text}'"

    def missed(self):
        return ("the window's words did not change, focus did not move and the "
                "app announced nothing")


def already(condition, heard):
    """Whether something the target announced before a wait began is what
    the wait is for, as the condition would say it was found, else None.

    An app can answer a step after its result was written, and the model,
    told nothing, asks to wait for it. The answer is already in hand, and
    watching for it to happen AGAIN runs to the end of the time.
    """
    for text in heard:
        found = condition.heard(text)
        if found:
            return found
    return None


# How a watch ends when the user's own input paused the run during it.
RESUMED = ("the user pressed a key or used the mouse, which paused the drive, "
           "and they have since let it carry on. What you were waiting for may "
           "have happened meanwhile, or been undone: look again before you act")


def watch(condition, heard, new_windows, seconds, stop, began=None,
          paused=None, wait_out=None, sleep=time.sleep, clock=time.monotonic):
    """Poll `condition` until it is met, a new window appears, the window can
    no longer be read, or `seconds` pass.

    `heard()` returns what the target announced since it was last asked;
    `new_windows()` the titles of windows the target's process has opened since
    the watch began; `stop()` raises if the user stopped the run. A ChannelError
    from the first reading is raised, since nothing was being watched yet.

    `began` is given by a caller that has already started the condition and
    counts the time from something of its own, such as the action the wait
    belongs to. It is a reading of `clock`.

    `paused()` says the user's own input has paused the run, and
    `wait_out()` blocks until they let it carry on, raising if they stop it.
    A pause ENDS the watch once it is over: a watch carried on through it
    reports nothing of the pause, the take-over or the hand-back, and Claude
    is silent for the rest of the wait.
    """
    if began is None:
        began = clock()
        condition.start()
    announced = []

    def done(found):
        return Waited(found, announced, clock() - began)

    while True:
        stop()
        if paused is not None and paused():
            wait_out()
            return done(RESUMED)
        for text in heard():
            found = condition.heard(text)
            if found:
                return done(found)
            announced.append(text)
        try:
            found = condition.check()
        except ChannelError as exc:
            return done(f"the window could no longer be read: {exc}")
        if found:
            return done(found)
        try:
            opened = new_windows()
        except ChannelError as exc:
            # The window can close between the check and this.
            return done(f"the window could no longer be read: {exc}")
        if opened:
            found = "the app opened a new window: " + "; ".join(
                f"'{title}'" for title in opened)
            if not isinstance(condition, AnythingChanged):
                found += (f". What was being waited for had not happened yet "
                          f"({condition.missed()}), and may be in that window")
            return done(found)
        if clock() - began >= seconds:
            return done(None)
        sleep(POLL)
