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
                 identity=None, popup=False):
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


def describe(title, found, scope=None, within=None, containing=None,
             nothing_readable=""):
    """`Channel.describe`'s reading of a window titled `title` whose numbered
    controls are `found`.

    Two narrowings, and they combine: `containing` lists only the controls
    mentioning given words, `within` only those `scope` holds, the part of
    the window the system found for it (None when the window has no such
    part). EVERY CONTROL IS STILL NUMBERED, listed or not: the numbers are
    what `activate` and `see` work from, so a narrowed reading that
    renumbered from one would make a number mean something different each
    time.

    A `within` the window has no part for is SAID AND IGNORED, not refused:
    the controls are all still there to list, and a refusal would cost a
    second look to reach them.

    `nothing_readable` is the system's account of a window with no controls
    at all, which differs by what makes a window read empty there.
    """
    lines = [f"Window: {title}"]
    in_menu = [item.index for item in found if item.popup]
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
    if not found:
        lines.append(nothing_readable)
        return Reading("\n".join(lines), empty=True)
    if within is not None and scope is None:
        lines.append(NO_PART[within])
    shown = [item for item in found
             if (scope is None or scope.holds(item.identity))
             and (containing is None or item.mentions(containing))]
    how = _narrowing(scope, containing)
    without = _without(scope, containing)
    if not shown:
        # Not `empty`: the window reads perfectly well, so this must not
        # send the run off to drive it by pictures and the mouse.
        lines.append(
            f"None of the {len(found)} things that can be acted on "
            f"{how}. Look again without {without} to see them all."
        )
        return Reading("\n".join(lines), empty=False)
    if len(shown) < len(found):
        lines.append(
            f"{len(shown)} of the {len(found)} things that can be acted "
            f"on {how}, by number:")
    else:
        lines.append(f"{len(found)} things can be acted on, by number:")
    lines.extend("  " + item.describe() for item in shown)
    if len(shown) < len(found):
        lines.append(
            "The numbers are the whole window's, so the ones left out "
            f"keep theirs. Look again without {without} to see them.")
    if len(shown) > LONG_READING:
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
