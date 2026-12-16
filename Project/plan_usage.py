"""Plan usage (the five hour and weekly limits) read from the CLI's rate limit
event, and the spoken sentences describing it. Pure: no wx, no SDK imports.

The CLI sends a `rate_limit_event` when any figure in it changes, including a
one point move in a percentage, so the latest one stays current until the next
arrives; a session's first reply always brings one. Its documented fields
describe ONE window (`rateLimitType`, `utilization`), and `utilization` is usually absent.
The figures for every window are in the undocumented `unifiedWindows` map:

    {"five_hour": {"utilization": 0.12, "resetsAt": 1791643800},
     "seven_day": {"utilization": 0.07, "resetsAt": 1791990000}}

Being undocumented, it is read defensively, falling back to the documented
single-window fields when it is missing.
"""

import time

from spoken import ordinal


# Spoken names, in the order they are read out. A window the CLI adds later is
# still read, after these, under a name built from its key.
_WINDOW_NAMES = {
    "five_hour": "Five hour limit",
    "seven_day": "Weekly limit",
    "seven_day_opus": "Weekly Opus limit",
    "seven_day_sonnet": "Weekly Sonnet limit",
    "overage": "Extra usage",
}


class Snapshot:
    """One rate limit event, reduced to what is spoken.

    windows: list of (key, fraction or None, resets_at epoch or None).
    status: "allowed", "allowed_warning" or "rejected", for the window named
    by limit_type, which is the one the CLI considers closest to binding.
    """

    def __init__(self, status, limit_type, windows):
        self.status = status
        self.limit_type = limit_type
        self.windows = windows


def parse(raw):
    """Snapshot from the raw `rate_limit_info` dict, or None if it holds no
    usable status."""
    if not isinstance(raw, dict) or not raw.get("status"):
        return None
    windows = []
    unified = raw.get("unifiedWindows")
    if isinstance(unified, dict):
        for key, w in unified.items():
            if isinstance(w, dict):
                windows.append((key, _fraction(w.get("utilization")), w.get("resetsAt")))
    if not windows and raw.get("rateLimitType"):
        windows.append((raw["rateLimitType"], _fraction(raw.get("utilization")),
                        raw.get("resetsAt")))
    order = list(_WINDOW_NAMES)
    windows.sort(key=lambda w: order.index(w[0]) if w[0] in order else len(order))
    return Snapshot(raw["status"], raw.get("rateLimitType"), windows)


def _fraction(value):
    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        return None


def window_name(key):
    return _WINDOW_NAMES.get(key) or (key or "Usage").replace("_", " ").capitalize()


def describe_reset(epoch, now=None):
    """'at 3:30 PM', 'tomorrow at 9 AM' or 'on Friday at 8 AM', in local time.
    Beyond a week the date is spelled out, never written in digits."""
    if not epoch:
        return ""
    now = now if now is not None else time.time()
    when = time.localtime(epoch)
    today = time.localtime(now)
    clock = _clock(when)
    days = (_day_number(when) - _day_number(today))
    if days <= 0:
        return f"at {clock}"
    if days == 1:
        return f"tomorrow at {clock}"
    if days < 7:
        return f"on {time.strftime('%A', when)} at {clock}"
    return f"on {ordinal(when.tm_mday)} {time.strftime('%B', when)} at {clock}"


def _day_number(t):
    return int(time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 12, 0, 0, 0, 0, -1)) // 86400)


def _clock(t):
    hour = t.tm_hour % 12 or 12
    suffix = "AM" if t.tm_hour < 12 else "PM"
    return f"{hour} {suffix}" if t.tm_min == 0 else f"{hour}:{t.tm_min:02d} {suffix}"


def _percent(fraction):
    return f"{round(fraction * 100)} percent used"


def describe(snap, now=None):
    """The full spoken summary: one sentence per window, then how old it is."""
    now = now if now is not None else time.time()
    parts = []
    limit_passed = False
    for key, fraction, resets in snap.windows:
        name = window_name(key)
        if resets and resets <= now:
            # The window has rolled over since the figure arrived, so the old
            # percentage is wrong and the new one comes with the next reply.
            parts.append(f"{name}: has reset since the last figure.")
            limit_passed = limit_passed or key == snap.limit_type
            continue
        used = _percent(fraction) if fraction is not None else "usage not reported"
        reset = describe_reset(resets, now)
        parts.append(f"{name}: {used}" + (f", resets {reset}." if reset else "."))
    if not parts:
        parts.append("Claude did not report any usage figures.")
    if snap.status == "rejected" and not limit_passed:
        parts.insert(0, f"{window_name(snap.limit_type)} reached.")
    return " ".join(parts)


_BRIEF_NAMES = {"five_hour": "5 hour", "seven_day": "week"}


def brief(snap, context_percent=None):
    """The status bar's usage field: 'Usage: context 34%, 5 hour 42%,
    week 18%'. Only the two main plan windows, to fit the field; Ctrl+U
    reads the rest.

    THREE FIGURES IN ONE FIELD, because they answer one question: how much
    is left. A field of its own for the context would be one more thing to
    listen past every time the status bar is read, and a screen reader reads
    every field in it.

    CONTEXT COMES FIRST. It is about THIS CONVERSATION rather than the
    account, which makes it the one the user can act on, by starting a new
    conversation."""
    parts = []
    if context_percent is not None:
        parts.append(f"context {round(context_percent)}%")
    if snap is not None:
        parts.extend(f"{_BRIEF_NAMES[key]} {round(fraction * 100)}%"
                     for key, fraction, _resets in snap.windows
                     if key in _BRIEF_NAMES and fraction is not None)
    if parts:
        return "Usage: " + ", ".join(parts)
    # Nothing at all yet against nothing usable in what did arrive: the first
    # is worth waiting for, the second is not.
    return "Usage: after first reply" if snap is None else "Usage: not reported"


def alert(previous, snap, now=None):
    """The sentence to announce unprompted, or None. Only a change INTO
    warning or rejected is announced: the event repeats on every reply, and
    the same warning read after every reply would bury the replies."""
    if snap.status == "allowed":
        return None
    if previous is not None and (previous.status, previous.limit_type) == (
            snap.status, snap.limit_type):
        return None
    name = window_name(snap.limit_type)
    reset = ""
    for key, _fraction_used, resets in snap.windows:
        if key == snap.limit_type:
            reset = describe_reset(resets, now)
    if snap.status == "rejected":
        return f"{name} reached." + (f" It resets {reset}." if reset else "")
    used = next((f for k, f, _r in snap.windows if k == snap.limit_type), None)
    figure = f", {round(used * 100)} percent used" if used is not None else ""
    return f"Approaching your {name.lower()}{figure}." + (
        f" It resets {reset}." if reset else "")
