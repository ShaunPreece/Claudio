"""The seam between an action and whatever actually performs it.

A run asks for "click at this point on this target" and a CHANNEL turns that into
a real click: synthetic input for a native window, through each system's acting
channel (`selfdrive.system.ActingChannel`), and nothing at all for a rehearsal
(`Rehearsal`, at the bottom of this file). Nothing here may assume a browser: an
inaccessible native app and a website reach Claude in the same shape.

  - AN ACTION REPORTS EVIDENCE, NOT SUCCESS. "It did not work" and "I cannot
    tell whether it worked" are different answers, and only the first may be
    repeated. Hence `landed` being three-valued.
  - A RETRY IS THE CALLER'S DECISION, NEVER THE CHANNEL'S. A click arriving
    twice buys the thing twice or toggles a setting back.

Shared by every system, so nothing here touches one.
"""

from dataclasses import dataclass, replace

from selfdrive import names
from system_names import TRAY


# What a channel knows about the effect of an action it performed.
MOVED = "moved"            # Something observably changed. The action landed.
NO_CHANGE = "no change"    # Checked, and nothing changed. The action did not land.
NO_EVIDENCE = "no evidence"  # Sent, and there was no way to tell either way.
# Sent, and a window that had been still redrew straight after. Likely to have
# done something, but not proof of what, so Claude is told "Sent", never "Done".
REDREW = "redrew"
# Sent as a screen reader's quick navigation key in a document. It moves the
# reader's own cursor, which nothing outside the reader can read.
READER = "reader"
NOT_SENT = "not sent"      # Refused before anything was sent.

# The most presses one send_key step may make.
MOST_PRESSES = 50
# Added to a repeated key's report when `stop_on` had to give up: pressing on
# blind could go past the control it was looking for.
LOST_FOCUS = ("Focus could not be read after the last press, so it stopped "
              "there. Look before pressing anything else.")
# The same, when a press closed the target or put another window in front of
# it, a dialog of its own included: the next press would act on that.
LEFT_FRONT = ("After the last press the target was no longer the window in "
              "front, so it stopped there. Look before pressing anything "
              "else.")
# The same, when the user paused or stopped the drive between presses.
INTERRUPTED = ("The user interrupted the drive then, so it stopped there. "
               "Look before pressing it again.")

# The parts of a window `describe` can narrow a reading to with `within`.
SCOPES = ("dialog", "focus")

# What each system's presence watcher (`system.PresenceWatcher`) says when it
# fails to start in a way it does not expect, the details going to the log.
WATCH_FAILED = ("Self Drive could not start watching for your keyboard and "
                "mouse.")


class Target:
    """A window that can be driven.

    `key` is what Claude passes back to name it again, valid for the length of
    a run. `name` is what the narration says out loud. `app` is the program
    the window belongs to, or "" when it cannot be told.
    """

    def __init__(self, key, name, app=""):
        self.key = str(key)
        self.name = name
        self.app = app

    def __repr__(self):
        return f"Target({self.key} {self.name!r})"

    def listing(self):
        """One line of a list of windows. THE APP IS NAMED because a title
        alone is ambiguous: "Settings" is Windows Settings or any app's own
        settings window, and telling them apart otherwise means bringing it
        forward and looking. Named even when it repeats the title: Windows
        Settings is titled "Settings" and its app is called "Settings", and
        leaving the app out there brings the ambiguity back."""
        if self.app:
            return f"{self.key}: {self.name} (app: {self.app})"
        return f"{self.key}: {self.name}"


def tray_listing(labels):
    """The apps with an icon in the tray (a Mac's menu bar) as one line of a
    list of windows."""
    return (f"With an icon in {TRAY}, each opened with open_app by its name, "
            f"with no need to open {TRAY} first: " + ", ".join(labels) + ".")


class Reading:
    """What describe() found: the text for Claude, and whether the window
    exposed anything at all, which the run reports to the user (`Run.see`)."""

    def __init__(self, text, empty):
        self.text = text
        self.empty = empty


def _with_sentence(text, sentence):
    """`text` with `sentence` after it, ending `text` first if nothing does."""
    end = "" if text.endswith((".", "!", "?")) else "."
    return f"{text}{end} {sentence}"


@dataclass(frozen=True)
class ActionResult:
    """What happened, in the terms the caller is allowed to reason about.

    `landed` is True, False or None, and None means nobody knows. A caller
    that treats None as False repeats actions that may already have happened.

    A result that differs from another in part is made with `noted` or
    `dataclasses.replace`, never field by field: a field left out, such as
    `opened`, leaves the drive on a window that has closed.
    """

    landed: bool | None
    evidence: str
    detail: str = ""
    # What was done, without the channel's verdict on it. Said instead of
    # `detail` when the app answered in a way the channel could not see, such
    # as announcing its new display: "nothing observable changed" beside
    # "Display is 12" contradicts it.
    action: str | None = None
    # Something the USER must hear about the step, worded for them, which the
    # run says aloud. `detail` and `action` reach only Claude, and a drive
    # speaks no tool results.
    warning: str | None = None
    # The window the action opened, which a drive goes on to drive
    # (`Run._perform`).
    opened: Target | None = None

    def noted(self, note, warning=None):
        """This result with `note`, a sentence, added to Claude's report of
        it, and `warning` to what the user hears."""
        return replace(
            self, detail=_with_sentence(self.detail, note),
            action=_with_sentence(self.action, note) if self.action else None,
            warning=" ".join(filter(None, (self.warning, warning))) or None)

    def as_dict(self):
        return {"landed": self.landed, "evidence": self.evidence,
                "detail": self.detail, "action": self.action}


class ChannelError(RuntimeError):
    """The action could not be attempted. Distinct from an action that was
    attempted and left no evidence, which is an ActionResult."""


class Channel:
    """What every driving channel provides.

    Subclasses raise ChannelError for anything they cannot do, rather than
    returning a result that reads like a failed action.
    """

    name = "channel"
    # False when actions are recorded rather than performed, which the run
    # announces at the start.
    acts = True
    # Whether the user has paused or stopped the drive, asked between the
    # presses of a repeated key, which would otherwise go on beneath the pause
    # dialog. The run sets it for as long as it drives (`Run.begin`).
    interrupted = staticmethod(lambda: False)

    def list_targets(self):
        raise NotImplementedError

    def describe(self, target, containing=None, within=None):
        """What is on the target right now, as a `Reading`. `containing`
        lists only the controls mentioning given words, `within` only those
        in one part of the window."""
        raise NotImplementedError

    def read(self, target, index=None, containing=None):
        """The words on the target, as text for Claude: the whole window, or
        everything one numbered control holds."""
        raise NotImplementedError

    def lines(self, target, containing=None):
        """The words on the target as a list of lines, for watching them
        change. The same reading as `read` of the whole window."""
        raise NotImplementedError

    def focus_now(self, target):
        """Where keyboard focus is, as the system's focus reading (on
        Windows a `uia.Focus`), or None when it is not in the target or cannot
        be told."""
        return None

    def focus_left(self, target, field):
        """Where focus is once it has moved off `field` (a `focus_now`
        reading) to another control of the target, else None: still on the
        field, behind another app, or unknown. Polled through a user's turn
        while they type, so a system whose full reading is costly answers
        "still there" with a cheaper question first.

        A field re-created under the same role and name counts as the same
        field: a web page can replace its element as the user types."""
        now = self.focus_now(target)
        if now is None or now.same_control(field) or (
                field.name and (now.role, now.name) == (field.role,
                                                        field.name)):
            return None
        return now

    def refocus(self, target, focus):
        """Put keyboard focus back on the control `focus` (a `focus_now`
        reading) describes, and say whether it is there now. Acts, so a
        rehearsal never does it."""
        return False

    def pixels(self, target):
        """The target's client area at full size, as (width, height, bytes)
        with four bytes a pixel top down, in the units `click` takes, or None
        when it cannot be photographed (`relocate`)."""
        return None

    def pid_of(self, target):
        """The process the target's window belongs to, or None, for telling
        the user's input to it from input to anything else."""
        return None

    def title_of(self, target):
        """The target's title now. `Target.name` is the title when the target
        was listed, and an app retitles its window as the user moves around
        in it."""
        return target.name

    def front_name(self):
        """What the window in front is called, for saying what took the front
        from the target, or "" when that cannot be told."""
        return ""

    def focus_in_front(self):
        """The control holding the keyboard in whatever is in front, Claudio
        included, in words, or "" when that cannot be told. For saying where
        the user's keys go, which no target-bound reading can."""
        return ""

    def notification_in_front(self):
        """Whether the window in front is a notification popup."""
        return False

    def numbered(self, target, index):
        """What the last reading numbered `index`, as a (control type, name)
        pair, or None when no reading gave that number."""
        return None

    def windows_of(self, target):
        """The visible windows of the target's process other than the target,
        as {handle: title}: its dialogs, and windows it opens."""
        return {}

    def window_in_front(self, target):
        """The title of a window of the target's process, other than the
        target, that is in front now, else None."""
        return None

    def listen(self, target):
        """Start collecting what the target announces, replacing whatever was
        listened to before. None stops listening."""

    def heard(self):
        """What the target has announced since this was last asked, oldest
        first."""
        return []

    def heard_settled(self):
        """`heard`, after an action, once the target has had a moment to
        answer it. A channel that hears nothing has nothing to wait for."""
        return self.heard()

    def see(self, target, grid=True):
        """A picture of the target, for an app whose tree says nothing: the
        system's picture (on Windows a `capture.Shot`), whose `self_drawn`
        says the window drew it rather than it being taken off the screen.
        A separate call rather than a fallback inside describe(), because it
        is slower and sends a picture of the user's window. `grid` overlays
        the labelled grid for clicking by position; a picture that is only
        being described goes without."""
        raise NotImplementedError

    def is_front(self, target):
        """Is the target, or a dialog it opened, already the window in front?"""
        raise NotImplementedError

    def closed(self, target):
        """Has the target's window closed? A channel that cannot tell says
        no, and its own steps report the failure."""
        return False

    def focus(self, target):
        """Bring the target forward, since synthetic input follows focus."""
        raise NotImplementedError

    def target_for(self, handle, title):
        """The target for a window as `foreground` names it, such as the
        user's own window to give back when a drive ends. On Windows that
        handle is already a target's key; a channel whose keys are its own
        finds the window."""
        return Target(handle, title)

    def launch(self, path):
        """Start an application."""
        raise NotImplementedError

    def launch_url(self, url):
        """Open a web address in the user's own default browser. Separate from
        `launch`: a running browser opens a tab, not a new window."""
        raise NotImplementedError

    def list_tray(self):
        """The labels of the apps in the notification area."""
        return []

    def tray_icon_of(self, label, path):
        """The tray icon of the app `label` installed at `path`, or None. By
        name here (`names.icon_for`), for a system whose icons cannot say
        which app they belong to."""
        return names.icon_for(label, self.list_tray())

    def open_from_tray(self, label):
        """Press a running app's tray icon and wait for the window it shows."""
        raise NotImplementedError

    def click(self, target, x, y, button="left", count=1):
        raise NotImplementedError

    def drag(self, target, from_x, from_y, to_x, to_y, button="left"):
        """Press at one point, travel to another, release. One call, so
        nothing can come between the press and the release."""
        raise NotImplementedError

    def activate(self, target, index):
        """Operate a control named in the last describe(), by its number."""
        raise NotImplementedError

    def set_field(self, target, index, text):
        """Put text into a numbered field without typing it."""
        raise NotImplementedError

    def focus_field(self, target, index):
        """Put keyboard focus in a numbered field for the user to type in,
        landed only once focus is there (`Run.your_turn`)."""
        raise NotImplementedError

    def type_text(self, target, text):
        raise NotImplementedError

    def send_key(self, target, key, times=1, stop_on=None):
        """Press a key or chord, up to `times` times, stopping early once focus
        is on a control whose name contains `stop_on`. One step however many
        presses: announcing each one repeats the same sentence. Between
        presses it also stops once the target has closed or lost the front,
        or `interrupted` says so."""
        raise NotImplementedError

    def scroll(self, target, x, y, amount):
        raise NotImplementedError


class Rehearsal:
    """Looks for real, acts for nothing: put before a system's reading
    channel, whose looking it keeps and whose acting it replaces.

    Every action is recorded and announced and none is performed, so the whole
    loop can be exercised against the real desktop. Reading IS real: it
    touches nothing, and a rehearsal that cannot see the app rehearses a
    different task.
    """

    name = "rehearsal"
    acts = False

    def __init__(self):
        super().__init__()
        self.performed = []

    def focus(self, target):
        return self._record("focus", target, {})

    def click(self, target, x, y, button="left", count=1):
        return self._record(
            "click", target, {"x": x, "y": y, "button": button, "count": count}
        )

    def drag(self, target, from_x, from_y, to_x, to_y, button="left"):
        return self._record(
            "drag", target,
            {"from": (from_x, from_y), "to": (to_x, to_y), "button": button},
        )

    def launch(self, path):
        self.performed.append(("launch", path, {}))
        return ActionResult(
            False, NOT_SENT, "Rehearsal mode: the app was not actually started."
        )

    def launch_url(self, url):
        self.performed.append(("launch url", url, {}))
        return ActionResult(
            False, NOT_SENT, "Rehearsal mode: the page was not actually opened."
        )

    def open_from_tray(self, label):
        self.performed.append(("open from tray", label, {}))
        return ActionResult(
            False, NOT_SENT, "Rehearsal mode: the tray icon was not pressed."
        )

    def activate(self, target, index):
        return self._record("activate", target, {"index": index})

    def set_field(self, target, index, text):
        return self._record("set field", target, {"index": index, "text": text})

    def focus_field(self, target, index):
        return self._record("focus field", target, {"index": index})

    def type_text(self, target, text):
        return self._record("type", target, {"text": text})

    def send_key(self, target, key, times=1, stop_on=None):
        return self._record("key", target, {"key": key, "times": times,
                                            "stop_on": stop_on})

    def scroll(self, target, x, y, amount):
        return self._record("scroll", target, {"x": x, "y": y, "amount": amount})

    def _record(self, action, target, detail):
        self.performed.append((action, target.key, detail))
        # NOT_SENT, not NO_EVIDENCE: a rehearsal is not an action that might
        # have worked.
        return ActionResult(
            False, NOT_SENT, "Rehearsal mode: the action was announced, not performed."
        )
