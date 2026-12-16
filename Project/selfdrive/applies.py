"""Whether a step still applies once its question has been answered.

A question can stay on screen for as long as the user likes, and they can
leave it to look at the app being driven. The app can also change by itself
meanwhile: a page refreshes, a session ends, a popup opens. So what a step
depends on is read as its question opens, before anything can touch the app,
and checked again when the user continues. Only then:

  - STILL THE SAME: the step goes ahead.
  - PUT RIGHT: focus moved, and is put back on the control the step needs;
    or the spot a click was aimed at moved, and the click follows it
    (`relocate`). Each is checked to have worked.
  - NO LONGER APPLIES: the step is refused with the reason, and Claude looks
    again before deciding.

What the user pressed in the app is part of it: Enter, Space or a click may
have done the step itself, and doing it again undoes it. Reading and moving
around do not count.

ONLY FOR A QUESTION. A pause is started by the user's own key, which has
reached the app before the pause is noticed, so there is no untouched "before"
to compare with, and a pause makes Claude look again instead
(`Run._on_pause_change`).
"""

from applog import log as _log
from spoken import spoken_list

from . import relocate


class Needs:
    """What one step depends on: the focused control (`focus`), the caret in
    it (`caret`, for typing), or points read off a picture (`points`, which
    `check` replaces with where they are now)."""

    def __init__(self, focus=False, caret=False, points=()):
        self.focus = focus or caret
        self.caret = caret
        self.points = list(points)
        self._before_focus = None
        self._before_picture = None
        self.read = False

    def read_before(self, channel, target):
        """Read what the step depends on. Called as its question opens, while
        the target is still in front and nothing has touched it."""
        self.read = True
        if self.focus:
            self._before_focus = _quietly(channel.focus_now, target)
        if self.points:
            self._before_picture = _quietly(channel.pixels, target)

    def check(self, channel, target, acted, touched):
        """None when the step can go ahead, else why it cannot, in words for
        Claude. `acted` names what the user pressed or clicked in the app
        while the question was up; `touched` is whether any of their input
        reached it."""
        if not self.read:
            return None
        if acted:
            return (f"while the question was up, the user pressed "
                    f"{spoken_list(acted)} in the app, which may have done "
                    f"the step or changed what it acts on")
        if self._before_focus is not None:
            why = self._check_focus(channel, target, touched)
            if why:
                return why
        if self.points:
            return self._check_points(channel, target, touched)
        return None

    def _check_focus(self, channel, target, touched):
        before = self._before_focus
        now = _quietly(channel.focus_now, target)
        if now is None:
            return ("focus in the app could not be read after the question"
                    if touched else None)
        if not _same_control(now, before):
            _log(f"applies: focus moved from {_label(before)} to "
                 f"{_label(now)}, putting it back")
            if not channel.refocus(target, before):
                return (f"focus moved from {_label(before)} to {_label(now)} "
                        f"while the question was up, and could not be put "
                        f"back")
            now = _quietly(channel.focus_now, target)
            if now is None or not _same_control(now, before):
                return (f"focus moved from {_label(before)} while the "
                        f"question was up, and could not be put back")
        if _value(now) != _value(before):
            return (f"the text in {_label(before)} changed while the "
                    f"question was up")
        if self.caret and _caret(now) != _caret(before):
            return (f"the cursor in {_label(before)} moved while the "
                    f"question was up, so typing would land somewhere else")
        return None

    def _check_points(self, channel, target, touched):
        before = self._before_picture
        after = _quietly(channel.pixels, target) if before else None
        if before is None or after is None:
            # Nothing to compare: only the user's own input says it moved.
            return ("the window could not be photographed to check the spot "
                    "was still there, and the user used the app while the "
                    "question was up" if touched else None)
        moved = []
        for index, (x, y) in enumerate(self.points):
            state, point = relocate.find(before, after, x, y)
            if state == relocate.LOST:
                return (f"what was at {x}, {y} is no longer there, or is in "
                        f"more than one place")
            if state == relocate.MOVED:
                moved.append(f"{x}, {y} to {point[0]}, {point[1]}")
                self.points[index] = point
        if moved:
            _log(f"applies: followed the spot from {'; '.join(moved)}")
        return None


def _quietly(read, target):
    """A reading, or None when it fails: failing to check is decided by the
    check, not raised into the step."""
    try:
        return read(target)
    except Exception as exc:
        _log(f"applies: {getattr(read, '__name__', 'read')} failed: "
             f"{type(exc).__name__}: {exc}")
        return None


def _same_control(now, before):
    """The same control, or one a page rebuilt with the same role and name,
    which is the same control to the user."""
    return now.same_control(before) or (
        bool(before.name) and (now.role, now.name) == (before.role,
                                                       before.name))


def _value(focus):
    # Windows cuts the value short and keeps its whole length beside it.
    return focus.value, getattr(focus, "length", None)


def _caret(focus):
    return (getattr(focus, "caret_line", None), getattr(focus, "column", None),
            getattr(focus, "selection", None))


def _label(focus):
    label = getattr(focus, "label", None)
    return label() if callable(label) else focus.describe()
