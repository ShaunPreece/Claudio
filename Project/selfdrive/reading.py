"""A window's reading as Claude is given it, from the controls each system's
tree reader found.

Each system finds the controls its own way (UI Automation on Windows, the
accessibility API on a Mac) and hands them over as `Control`s; the wording
of `look` and `read` is written once, here, so a drive reads the same on
both. Shared by every system, so nothing here touches one.
"""

from selfdrive.channel import Reading


# Longer than this, an automation id is generated rather than chosen, and
# tells Claude nothing a number does not.
_ID_LIMIT = 60

# Past this many controls, a reading is long enough that `read` was
# probably the tool wanted: a window with a list in it runs to hundreds.
LONG_READING = 30

# The most controls one reading lists, and the most it reads in full looking
# for those that mention given words: each control is a dozen questions to
# the app.
MOST_LISTED = 300
_MOST_SEARCHED = 2000

# Room for less than this much of a line that does not fit is not worth
# giving: the line is left for a reading narrowed to it.
_LEAST_PART = 200

# How much of one control's text a reading by number returns, and how much of
# it is searched for `containing`: a long text box or log runs well past what
# is worth returning, and the words wanted are often near its end.
CONTROL_TEXT_LIMIT = 20000
SEARCHED_TEXT = 200000

# Ends a reading that left something out.
CUT_SHORT = "(Cut short, with more to come.)"

# Why a `within` narrowed nothing. Said rather than refused, and the reading
# goes on to list the whole window.
NO_PART = {
    "dialog": "No dialog is open in this window, so this is all of it.",
    "focus": "Nothing in this window has focus, so this is all of it.",
}


def same_control(expect, kind, name):
    """Whether (`kind`, `name`) is the control a reading gave as `expect`,
    `kind` being the system's own control type or role.

    A STATE ADDED TO OR DROPPED FROM THE END OF THE NAME KEEPS IT THE SAME
    CONTROL. An app that keeps a disabled button focusable says so in its name
    ("Set as default account, unavailable"), and the name changes the moment it
    is enabled. Any other change of name is a different control, on purpose:
    a Play button that now says Pause would do the opposite of what was asked.
    """
    expected_kind, expected_name = expect
    if kind != expected_kind:
        return False
    if name == expected_name:
        return True
    short, long = sorted((name, expected_name), key=len)
    return bool(short) and long.startswith((short + ", ", short + " ("))


def shortened(text, limit, words=None):
    """`text` in at most `limit` characters, "..." marking each end that was
    cut. The part kept holds the first of `words`, when they are given and
    are in it: a reading narrowed to them has to show them."""
    if len(text) <= limit:
        return text
    start = 0
    words = words or ""
    at = text.casefold().find(words.casefold())
    if at >= 0 and at + len(words) > limit:
        start = min(max(at - limit // 4, 0), len(text) - limit)
    end = start + limit
    return (("..." if start else "") + text[start:end]
            + ("..." if end < len(text) else ""))


class WindowText:
    """The words in a window, as lines in reading order, gathered as a
    system's tree reader walks it. `cut` is True when some were left out for
    want of room."""

    def __init__(self, limit, containing=None):
        self.lines = []
        self.cut = False
        # Characters still to be had.
        self.room = limit
        self._containing = containing.casefold() if containing else None

    def add(self, line):
        """Keep `line`, or as much of it as there is room for, unless it has
        none of the words wanted. Returns False once there is no room for
        another."""
        if self._containing and self._containing not in line.casefold():
            return True
        if len(line) <= self.room:
            self.lines.append(line)
            self.room -= len(line) + 1
            return True
        self.cut = True
        if self.room >= _LEAST_PART or not self.lines:
            self.lines.append(shortened(line, self.room, self._containing))
        self.room = 0
        return False


def useful_id(automation_id, name):
    """Whether an automation id is worth a place in a reading. A Win32 dialog
    gives every control its numeric resource id, which is no handle at all."""
    return (bool(automation_id) and not automation_id.isdigit()
            and automation_id != name and len(automation_id) <= _ID_LIMIT)


class Control:
    """One numbered control of a reading.

    NOT a live element: those cannot cross threads, and a tool call arrives
    on a different thread from the one that read the tree. The element is
    looked up again by its index when it is acted on.

    `control` is the system's own kind of control (a UIA control type id, an
    AX role), which with the name is the `signature` checked before acting on
    a number. `role` is that kind as the reading says it. The shortcut, access
    key and help text are what a screen reader speaks after the name. The
    automation id is the developer's name for the control, which stays the
    same from one run to the next while the numbers do not.
    """

    def __init__(self, index, name, control, role, enabled, offscreen=False,
                 shortcut="", access_key="", help_text="", automation_id="",
                 focused=False, caret_line=None, box=None, state="",
                 identity=None, popup=False, covered=False):
        self.index = index
        self.name = name
        self.control = control
        self.role = role
        self.enabled = enabled
        self.offscreen = offscreen
        self.shortcut = shortcut
        self.access_key = access_key
        self.help_text = help_text
        self.automation_id = automation_id
        self.focused = focused
        self.caret_line = caret_line
        # (left, top, right, bottom) in window coordinates, or None when the
        # tree gives no position or the control is out of view.
        self.box = box
        # What the control says about itself: "checked", "open", "showing
        # 'Ireland'".
        self.state = state
        # What a `scope` tests to tell whether it holds this control.
        self.identity = identity
        # In an open popup menu rather than the window itself.
        self.popup = popup
        # Under something else on screen, such as a dialog, so not to be
        # outlined in a picture. Known only where the reading asked.
        self.covered = covered

    @property
    def signature(self):
        """What the number stood for, to be checked when it is acted on."""
        return self.control, self.name

    def mentions(self, words):
        """Whether `words`, ignoring case, are anywhere in what this control
        says about itself. The index is left out: a search for a digit would
        otherwise match half the window.
        """
        words = words.casefold()
        return any(words in (part or "").casefold() for part in (
            self.name, self.role, self.state, self.help_text,
            self.automation_id, self.shortcut, self.access_key))

    def describe(self):
        text = f"{self.index}: {self.role}"
        if self.name:
            text += f" '{self.name}'"
        else:
            text += ", no name"
        if self.shortcut:
            text += f", shortcut {self.shortcut}"
        if self.access_key and self.access_key != self.shortcut:
            text += f", access key {self.access_key}"
        if self.help_text and self.help_text != self.name:
            text += f", help '{self.help_text}'"
        if useful_id(self.automation_id, self.name):
            text += f", id '{self.automation_id}'"
        if self.state:
            text += f", {self.state}"
        if not self.enabled:
            text += " (unavailable)"
        if self.offscreen:
            text += " (scrolled out of view)"
        if self.focused:
            text += " (has focus)"
        if self.caret_line is not None:
            text += f", caret on the line '{self.caret_line}'"
        return text


class Scope:
    """One part of a window, as the identities of everything inside it.

    A READING IS NARROWED BY FILTERING THE WHOLE WINDOW'S WALK, never by
    walking the part's own subtree: `activate` and `see` work from the numbers
    the whole window's reading hands out, so numbering a dialog's controls
    from one would make a number mean a different control each time. The
    subtree is read for its identities alone. So a narrowed reading's numbers
    need not start at 1, and low ones are no sign of renumbering.
    """

    __slots__ = ("label", "ids")

    def __init__(self, label, ids):
        # What to call this part in the reading: "the dialog 'Settings'".
        self.label = label
        self.ids = ids

    def holds(self, identity):
        return identity is not None and identity in self.ids


class Controls(list):
    """The controls a reading lists, gathered as a system's tree reader walks
    the window: each is given its number (`number`), and those worth reading
    in full are read and passed to `add`.

    NARROWED BEFORE THE LIMIT, so `scope` and `containing` reach a control
    however far down a long window it is. EVERY CONTROL IS STILL NUMBERED,
    listed or not (`signatures`): the numbers are what `activate` and `see`
    work from, so a narrowed reading that renumbered from one would make a
    number mean something different each time.

    AN OPEN POPUP MENU HAS A LIMIT OF ITS OWN. Its controls are numbered
    last, and while it is open they are the ones that can be acted on.

    `cut` is True when controls that belong in the reading were left out."""

    def __init__(self, scope=None, containing=None, limit=MOST_LISTED):
        super().__init__()
        self.scope = scope
        self.containing = containing
        self.signatures = {}
        # The numbers of the controls in an open popup menu.
        self.menu = []
        self.cut = False
        self._limit = limit
        # How many are listed, and read in full, by whether in a popup.
        self._listed = {False: 0, True: 0}
        self._read = {False: 0, True: 0}

    def number(self, control, name, identity=None, popup=False):
        """Give the walk's next control its number. Returns the number when
        the control is to be read in full, else None."""
        index = len(self.signatures) + 1
        self.signatures[index] = (control, name)
        if popup:
            self.menu.append(index)
        if self.scope is not None and not self.scope.holds(identity):
            return None
        if (self._listed[popup] >= self._limit
                or self._read[popup] >= _MOST_SEARCHED):
            self.cut = True
            return None
        self._read[popup] += 1
        return index

    def add(self, control):
        """List a control read in full, if it mentions the words wanted."""
        if self.containing is None or control.mentions(self.containing):
            self.append(control)
            self._listed[control.popup] += 1

    def renumbers(self, last):
        """Whether a number in `last`, an earlier reading's `signatures`, now
        names another control."""
        return any(self.signatures.get(index, signature) != signature
                   for index, signature in (last or {}).items())


def _narrowing(scope, containing):
    """What the controls listed have in common, as the end of "the things
    that can be acted on ..."."""
    how = []
    if scope is not None:
        how.append(f"are in {scope.label}")
    if containing is not None:
        how.append(f"mention '{containing}'")
    return " and ".join(how)


def _without(scope, containing):
    """What to drop to see the whole window again."""
    return " or ".join(
        word for word, used in
        (("within", scope is not None), ("containing", containing is not None))
        if used)


def _headline(found, how):
    """What the list that follows is: how many controls, out of how many."""
    total = len(found.signatures)
    if found.cut:
        # Not "of the total": the walk may have stopped before counting it.
        what = f"things that can be acted on {how}".rstrip()
        return (f"{len(found)} {what}, by number. THERE ARE MORE LIKE THESE "
                f"than one look lists: look again with "
                f"{'different or longer words in ' if found.containing else ''}"
                f"containing to reach the rest.")
    if len(found) < total:
        return (f"{len(found)} of the {total} things that can be acted "
                f"on {how}, by number:")
    return f"{total} things can be acted on, by number:"


def describe(title, found, within=None, nothing_readable=""):
    """`Channel.describe`'s reading of a window titled `title`, whose
    controls are `found`, a `Controls` already narrowed: by `containing` to
    those mentioning given words, by `within` to those `found.scope` holds,
    the part of the window the system found for it (None when the window has
    no such part).

    A `within` the window has no part for is SAID AND IGNORED, not refused:
    the controls are all still there to list, and a refusal would cost a
    second look to reach them.

    `nothing_readable` is the system's account of a window with no controls
    at all, which differs by what makes a window read empty there.
    """
    lines = [f"Window: {title}"]
    in_menu = found.menu
    if in_menu:
        # Ahead of the list: while it is open, every key goes to the menu,
        # and a Tab or a letter meant for the window chooses in it.
        numbers = (f"number {in_menu[0]} is" if len(in_menu) == 1 else
                   f"numbers {in_menu[0]} to {in_menu[-1]} are")
        lines.append(
            f"A menu is open over the window: {numbers} in it. It takes "
            f"every key until it closes, "
            f"so activate one of its items, or press Escape to close it, "
            f"before doing anything else.")
    if not found.signatures:
        lines.append(nothing_readable)
        return Reading("\n".join(lines), empty=True)
    if within is not None and found.scope is None:
        lines.append(NO_PART[within])
    how = _narrowing(found.scope, found.containing)
    without = _without(found.scope, found.containing)
    if not found:
        # Not `empty`: the window reads perfectly well, so this must not
        # send the run off to drive it by pictures and the mouse.
        lines.append(
            f"None of the {'first ' if found.cut else ''}"
            f"{len(found.signatures)} things that can be acted on "
            f"{how}{', and the window has more' if found.cut else ''}. "
            f"Look again without {without} to see "
            f"{'the first of them' if found.cut else 'them all'}."
        )
        return Reading("\n".join(lines), empty=False)
    lines.append(_headline(found, how))
    lines.extend("  " + item.describe() for item in found)
    if without and len(found) < len(found.signatures):
        lines.append(
            "The numbers are the whole window's, so the ones left out "
            f"keep theirs. Look again without {without} to see them.")
    if len(found) > LONG_READING:
        lines.append(
            "That is a long list. For the WORDS on screen rather than "
            "something to press, read with containing is usually the "
            "better tool." + ("" if within else " To work in a dialog, or "
            "around wherever focus is, look again with within."))
    lines.append(
        "Use activate with the number to press one. That works without "
        "focus and without the keyboard, so it is not swallowed by a screen "
        "reader's reading mode the way a single letter shortcut is. If what "
        "you need is not in this list, or one has no name, see shows the "
        "window as a picture with each control outlined by its number."
    )
    return Reading("\n".join(lines), empty=False)


def control(text, containing=None):
    """`Channel.read`'s reading of one numbered control, `text` being what
    the system's reader made of it: a first line naming the control, then
    what it holds. `containing` keeps only the lines after the first with
    those words in them, ignoring case, as a window reading does, up to
    `CONTROL_TEXT_LIMIT` of them; `text` then holds up to `SEARCHED_TEXT`."""
    if not containing:
        return text
    first, *rest = text.split("\n")
    found = WindowText(CONTROL_TEXT_LIMIT, containing)
    cut = CUT_SHORT in rest
    for line in rest:
        if line != CUT_SHORT and not found.add(line):
            break
    if found.lines:
        return "\n".join([first, *found.lines,
                          *([CUT_SHORT] if cut or found.cut else [])])
    further = (", but the control holds more than one reading covers, so it "
               "may be further on" if cut else "")
    return f"{first}\nNo text containing '{containing}'{further}."


def read(title, text_lines, cut, containing=None):
    """`Channel.read`'s reading of a whole window titled `title`: its
    `text_lines`, `cut` True when the system's reader stopped with more to
    come."""
    lines = [f"Window: {title}"]
    if not text_lines and cut:
        lines.append(
            f"No text containing '{containing}' in the part that was read, "
            f"but the window holds more than one reading covers, so it may "
            f"be further on."
            if containing else
            "No text in the part that was read, but the window holds more "
            "than one reading covers. Use look or see.")
        return "\n".join(lines)
    if not text_lines:
        lines.append(
            f"No text containing '{containing}'." if containing else
            "No text in it. If look also finds nothing, use see."
        )
        return "\n".join(lines)
    lines.extend(text_lines)
    if cut:
        lines.append(
            "(Cut short, with more to come."
            + ("" if containing else " Pass containing to read only the "
               "lines with given words in them.") + ")"
        )
    return "\n".join(lines)
