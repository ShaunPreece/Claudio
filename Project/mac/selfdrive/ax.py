"""Another app's window read through the macOS accessibility API: the
numbered controls of `look`, the words of `read`, and the parts `within`
narrows to. The Mac counterpart of `win/selfdrive/uia.py`'s reading half.

  - ELEMENTS ARE NOT KEPT ACROSS CALLS. A tool call arrives on a different
    thread from the one that read the tree, and the app may have rebuilt its
    tree since, so a number is looked up again by walking (`element_at`).
  - EVERY READ HAS A TIMEOUT (`_TIMEOUT`), set on the app element and so
    inherited by everything read through it: a hung app costs a second per
    read, not the drive.
  - THE WALK IS CAPPED (`_WALK_LIMIT`): a web page or a long list runs to
    tens of thousands of elements. `containing` gets past the limit on the
    characters returned, not this one: it searches only what the walk visits.

Needs the Accessibility permission, which Claudio asks for already
(`stop_reader_permission`).
"""

import ApplicationServices as ax

from selfdrive.reading import (
    CONTROL_TEXT_LIMIT,
    CUT_SHORT,
    MOST_LISTED,
    Control,
    Controls,
    Scope,
    WindowText,
    same_control,
    shortened,
)


class AxError(RuntimeError):
    """The window could not be read at all."""


# Seconds one read may take before the app is treated as not answering.
_TIMEOUT = 1.0
# The most elements one walk visits.
_WALK_LIMIT = 5000

# How much text one reading returns, as on Windows (`uia.WINDOW_TEXT_LIMIT`).
WINDOW_TEXT_LIMIT = 6000
# A value longer than this is shortened in a reading of the whole window.
_LINE_VALUE_LIMIT = 200
_CARET_LINE_LIMIT = 200

# Roles a user can act on, and the web area, which is where typing goes in a
# browser as a text area is in an editor.
NUMBERED = {
    "AXButton", "AXCheckBox", "AXRadioButton", "AXPopUpButton",
    "AXComboBox", "AXTextField", "AXTextArea", "AXSlider", "AXIncrementor",
    "AXLink", "AXMenuItem", "AXMenuButton", "AXDisclosureTriangle",
    "AXColorWell", "AXDateField", "AXDateTimeArea", "AXRow", "AXWebArea",
    "AXMenuBarItem",
}
# An option in a list box, which the API gives as static text inside the
# list, as Safari does for a select element and an ARIA listbox. Numbered
# under this role of its own, which no element reports.
OPTION = "AXOption"
# Web dialogs: an open <dialog> or role="dialog" is a group, not a sheet.
_WEB_DIALOGS = {"AXApplicationDialog", "AXApplicationAlertDialog"}
# Kept with no name and no size: a field is where typing goes, named or not.
_TEXT_INPUTS = {"AXTextField", "AXTextArea", "AXComboBox"}
# Roles whose value is what they show.
_HAS_VALUE = {"AXTextField", "AXTextArea", "AXComboBox", "AXPopUpButton",
              "AXSlider", "AXIncrementor", "AXDateField", "AXDateTimeArea"}
# Roles whose AXExpanded is their own. A web view answers AXExpanded false
# for every element, buttons and the page itself included, so elsewhere it
# says nothing.
_EXPANDS = {"AXPopUpButton", "AXComboBox", "AXMenuButton"}
# Text whose words a reading of the window is for.
_TEXTUAL = {"AXStaticText"}
# What `within="focus"` narrows to: the nearest of these around focus.
_REGIONS = {"AXSheet", "AXList", "AXTable", "AXOutline", "AXGroup",
            "AXTabGroup", "AXToolbar", "AXScrollArea", "AXSplitGroup",
            "AXWebArea"}
# How far up from focus `_focused_region` climbs looking for the window.
_ANCESTOR_DEPTH = 60

# The roles whose text names a row, and which, inside a numbered row, are its
# cells rather than controls of their own: the row is what is chosen.
_CELL_TEXT = {"AXStaticText", "AXTextField"}
# How far above a text to look for the control whose name it repeats: a link,
# with a layer or two of markup between.
_HOLDER_DEPTH = 5
# How far into a row, and how many pieces of text, name an unnamed row.
_ROW_TEXT_DEPTH = 3
# How much of a row is searched for its cells.
_CELL_LIMIT = 50
_ROW_TEXT_PARTS = 3

_CHECKED = {0: "not checked", 1: "checked", 2: "partly checked"}
_SWITCHED = {0: "off", 1: "on"}

# AXMenuItemCmdModifiers: Command is assumed unless bit 3 says otherwise.
_SHIFT, _OPTION, _CONTROL, _NO_COMMAND = 1, 2, 4, 8


def app_element(pid):
    app = ax.AXUIElementCreateApplication(pid)
    ax.AXUIElementSetMessagingTimeout(app, _TIMEOUT)
    return app


def read(element, attribute):
    """The attribute's value, or None when the element has none or does not
    answer."""
    err, value = ax.AXUIElementCopyAttributeValue(element, attribute, None)
    return value if err == ax.kAXErrorSuccess else None


def alive(element):
    """Whether the element still exists: a closed window answers every read
    with kAXErrorInvalidUIElement."""
    err, _ = ax.AXUIElementCopyAttributeValue(element, "AXRole", None)
    return err != ax.kAXErrorInvalidUIElement


def pid_of(element):
    err, pid = ax.AXUIElementGetPid(element, None)
    return pid if err == ax.kAXErrorSuccess else None


def _text(value):
    return value.strip() if isinstance(value, str) else ""


def name_of(element):
    """What VoiceOver calls the element: its title, the text labelling it,
    or its description, in that order. A row with none of them is named by
    the text inside it, as VoiceOver reads it."""
    name = _text(read(element, "AXTitle"))
    if name:
        return name
    label = read(element, "AXTitleUIElement")
    if label is not None:
        name = _text(read(label, "AXValue")) or _text(read(label, "AXTitle"))
        if name:
            return name
    name = _text(read(element, "AXDescription"))
    if name or read(element, "AXRole") != "AXRow":
        return name
    return _text_inside(element)


def _text_inside(element):
    """The text within a few levels of `element`, joined: a table or outline
    row's name is in the text of its cells (System Settings' sidebar is all
    such rows). A cell can be a text field, as in an AppKit list or outline
    whose items can be renamed."""
    words = []
    stack = [(child, 1) for child in reversed(_children(element))]
    while stack and len(words) < _ROW_TEXT_PARTS:
        child, depth = stack.pop()
        if read(child, "AXRole") in _CELL_TEXT:
            text = _text(read(child, "AXValue"))
            if text:
                words.append(text)
        elif depth < _ROW_TEXT_DEPTH:
            stack.extend((grand, depth + 1)
                         for grand in reversed(_children(child)))
    return ", ".join(words)


def role_words(element, role):
    """The role as VoiceOver says it, in the user's own language. An option
    in a list box is text to the API (`OPTION`), and is called an option."""
    if role == OPTION:
        return "option"
    return _text(read(element, "AXRoleDescription")).lower() or role[2:].lower()


def _has_attribute(element, attribute):
    err, names = ax.AXUIElementCopyAttributeNames(element, None)
    return err == ax.kAXErrorSuccess and attribute in (names or ())


def _is_option(element, role):
    """Whether a list's child is an option: static text, as Safari gives a
    select's, or a selectable text field, as an AppKit combo box's open list
    gives its items."""
    return role == "AXStaticText" or (
        role == "AXTextField" and _has_attribute(element, "AXSelected"))


def _secure(element):
    return read(element, "AXSubrole") == "AXSecureTextField"


def value_text(element):
    """The element's value as text, or "" for none, a password, or a value
    that is not words (a checkbox's 0 or 1 is said as its state)."""
    if _secure(element):
        return ""
    value = read(element, "AXValue")
    if isinstance(value, str):
        return value
    if hasattr(value, "timeIntervalSince1970"):
        # A date picker's NSDate, as the user's own calendar shows it.
        import datetime

        return datetime.datetime.fromtimestamp(
            value.timeIntervalSince1970()).strftime("%-d %B %Y")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        role = read(element, "AXRole")
        if role in ("AXSlider", "AXIncrementor"):
            return f"{value:g}"
    return ""


def one_line(text, limit=None):
    """Text as one line of a reading. Only line breaks are folded, so typed
    tabs and spaces can still be counted."""
    text = " ".join(part.strip() for part in text.splitlines()).strip()
    if limit is not None and len(text) > limit:
        text = text[:limit] + "..."
    return text


def _state_words(element, role):
    words = []
    if role in _HAS_VALUE:
        value = value_text(element)
        if value:
            words.append(f"showing '{one_line(value, _LINE_VALUE_LIMIT)}'")
    subrole = read(element, "AXSubrole")
    if role == "AXCheckBox":
        value = read(element, "AXValue")
        if isinstance(value, int):
            names = _SWITCHED if subrole == "AXSwitch" else _CHECKED
            words.append(names.get(value, "partly set"))
    if role == "AXRadioButton":
        value = read(element, "AXValue")
        if isinstance(value, int):
            words.append("selected" if value else "not selected")
    if role == "AXDisclosureTriangle":
        value = read(element, "AXValue")
        if isinstance(value, int):
            words.append("open" if value else "closed")
    if role in _EXPANDS:
        expanded = read(element, "AXExpanded")
        if isinstance(expanded, bool):
            words.append("open" if expanded else "closed")
    elif role == "AXButton" and _has_attribute(element, "AXExpanded"):
        # A disclosure button: a web view answers AXExpanded for every
        # element when asked, but lists it only for those that have it.
        expanded = read(element, "AXExpanded")
        if isinstance(expanded, bool):
            words.append("expanded" if expanded else "collapsed")
    if role == OPTION:
        selected = read(element, "AXSelected")
        words.append("selected" if selected is True else "not selected")
    if subrole == "AXOutlineRow":
        # Every row answers AXDisclosing, and false for a row with nothing to
        # show, so a row is open only if it shows rows, and closed only if it
        # has a triangle to open it with.
        if read(element, "AXDisclosedRows"):
            words.append("open")
        elif any(read(child, "AXRole") == "AXDisclosureTriangle"
                 for child in _children(element)):
            words.append("closed")
        elif _has_attribute(element, "AXExpanded"):
            # A web tree's item, with no triangle and no disclosed rows.
            expanded = read(element, "AXExpanded")
            if isinstance(expanded, bool):
                words.append("open" if expanded else "closed")
    if role == "AXRow":
        selected = read(element, "AXSelected")
        if isinstance(selected, bool):
            words.append("selected" if selected else "not selected")
    return ", ".join(words)


# Key equivalents AppKit gives as a control character, or as a character
# from the range it keeps for keys with no character (NSF1FunctionKey and
# its neighbours), by name.
_KEY_NAMES = {
    "\x08": "Delete", "\x7f": "Delete", "\t": "Tab", "\r": "Return",
    "\x03": "Enter", "\x1b": "Escape", " ": "Space",
    "\uf700": "Up Arrow", "\uf701": "Down Arrow", "\uf702": "Left Arrow",
    "\uf703": "Right Arrow", "\uf728": "Forward Delete", "\uf729": "Home",
    "\uf72b": "End", "\uf72c": "Page Up", "\uf72d": "Page Down",
}
_F1 = 0xF704


def _key_name(char):
    if char in _KEY_NAMES:
        return _KEY_NAMES[char]
    if len(char) == 1 and _F1 <= ord(char) < _F1 + 35:
        return f"F{ord(char) - _F1 + 1}"
    return char.upper()


def _shortcut(element):
    """A menu item's key equivalent, as "Command+Shift+S"."""
    key = read(element, "AXMenuItemCmdChar")
    key = str(key) if key else ""
    if not key:
        return ""
    mods = read(element, "AXMenuItemCmdModifiers") or 0
    parts = []
    if mods & _CONTROL:
        parts.append("Control")
    if mods & _OPTION:
        parts.append("Option")
    if mods & _SHIFT:
        parts.append("Shift")
    if not mods & _NO_COMMAND:
        parts.append("Command")
    return "+".join(parts + [_key_name(key)])


def _point(value, kind):
    if value is None:
        return None
    ok, point = ax.AXValueGetValue(value, kind, None)
    return point if ok else None


def frame(element):
    """(x, y, width, height) on screen, top-left origin, or None."""
    origin = _point(read(element, "AXPosition"), ax.kAXValueCGPointType)
    size = _point(read(element, "AXSize"), ax.kAXValueCGSizeType)
    if origin is None or size is None:
        return None
    return origin.x, origin.y, size.width, size.height


def _has_area(element):
    """Whether the element takes up any room."""
    found = frame(element)
    return found is not None and found[2] > 0 and found[3] > 0


def _box(element, window_frame):
    """The element's (left, top, right, bottom) in window coordinates, or
    None when it has no size or lies outside the window, as a control
    scrolled out of view does."""
    found = frame(element)
    if found is None or window_frame is None:
        return None
    x, y, width, height = found
    if width <= 0 or height <= 0:
        return None
    wx, wy, ww, wh = window_frame
    left, top = round(x - wx), round(y - wy)
    right, bottom = round(left + width), round(top + height)
    if right <= 0 or bottom <= 0 or left >= ww or top >= wh:
        return None
    return left, top, right, bottom


def _caret_line(element):
    """The line the insertion point is on in a focused text field."""
    line = read(element, "AXInsertionPointLineNumber")
    if not isinstance(line, int):
        return None
    err, span = ax.AXUIElementCopyParameterizedAttributeValue(
        element, "AXRangeForLine", line, None)
    if err != ax.kAXErrorSuccess or span is None:
        return None
    err, words = ax.AXUIElementCopyParameterizedAttributeValue(
        element, "AXStringForRange", span, None)
    if err != ax.kAXErrorSuccess or not isinstance(words, str):
        return None
    return one_line(words, _CARET_LINE_LIMIT)


def _children(element):
    return list(read(element, "AXChildren") or ())


def walk_all(root, limit=_WALK_LIMIT):
    """Every element under `root`, root first, in reading order, each once.

    A TREE CAN HOLD A CYCLE. Safari's date field has a stepper that lists
    itself among its own children once the page has shown a modal dialog,
    so a walk that does not remember where it has been circles it until the
    cap and reads nothing after it."""
    stack = [root]
    walked = set()
    while stack and len(walked) < limit:
        element = stack.pop()
        if element in walked:
            continue
        walked.add(element)
        yield element
        stack.extend(reversed(_children(element)))


def _numbered(window, app):
    """Yield (element, role, name, popup) for each element a reading numbers.

    THE ONE DEFINITION OF THE NUMBERING: `read_window` hands the numbers out
    and `element_at` looks them up again, so both walk this.

    THE APP'S MENU BAR COMES AFTER THE WINDOW, its menus by name. On a Mac
    it belongs to the app, not the window, so without this a drive reaches
    only the menu items that have a shortcut. A closed menu still lists all
    its items (Finder's File menu has 43), so a menu's items are numbered
    only while it is open, which its menu bar item says by being selected.

    AN OPEN MENU COMES LAST, its items marked as in a popup: one opened from
    a pop-up button sits inside the window's tree, a context menu is a child
    of the app, and a menu bar menu is its menu bar item's. Last, so opening
    a menu leaves every number in the window and the menu bar as it was.

    AN UNNAMED CONTROL IS KEPT IF IT HAS A SIZE, because `see` outlines it
    with its number: an icon button with no label is the usual case.

    AN UNNAMED ROW IS NEVER KEPT. A row is named by the text in its cells,
    so one with no name holds nothing to act on, and anything else in it is
    numbered on its own. System Settings' sidebar has such rows between its
    groups, whose height flips between 0 and 19 from one read to the next,
    so numbered by size they come and go between `look` and `activate` and
    move every number after them (DevTools/ax_renumber_probe.py).
    """
    menus = []
    seen = set()
    options = set()
    # A numbered row's cells, and a date picker's stepper: parts of a control
    # already numbered, so not numbered again.
    parts = set()

    def visit(root, popup):
        # Remembers where it has been for the reason `walk_all` does.
        stack = [root]
        walked = set()
        while stack and len(walked) < _WALK_LIMIT:
            element = stack.pop()
            if element in walked:
                continue
            walked.add(element)
            role = read(element, "AXRole")
            if role == "AXMenu" and not popup:
                menus.append(element)
                continue
            if element in parts:
                stack.extend(reversed(_children(element)))
                continue
            if role == "AXList":
                options.update(_children(element))
            elif role == "AXDateTimeArea":
                # Its stepper and the stepper's unnamed arrows.
                parts.update(walk_all(element, _CELL_LIMIT))
                parts.discard(element)
            elif element in options and _is_option(element, role):
                name = name_of(element) or _text(read(element, "AXValue"))
                if name and element not in seen:
                    seen.add(element)
                    yield element, OPTION, name, popup
                continue
            if role in NUMBERED and element not in seen:
                seen.add(element)
                name = name_of(element)
                # A menu's separator is an unnamed menu item with a size.
                if name or role in _TEXT_INPUTS or (
                        role not in ("AXRow", "AXMenuItem")
                        and _has_area(element)):
                    if role == "AXRow" and name:
                        parts.update(
                            cell for cell in walk_all(element, _CELL_LIMIT)
                            if read(cell, "AXRole") == "AXTextField")
                    yield element, role, name, popup
            # A submenu, like a menu bar menu, lists its items while closed,
            # so they are read only while its item is selected, that is open.
            if (popup and role == "AXMenuItem"
                    and read(element, "AXSelected") is not True):
                continue
            stack.extend(reversed(_children(element)))

    yield from visit(window, False)
    bar = read(app, "AXMenuBar")
    for item in _children(bar) if bar is not None else ():
        if read(item, "AXRole") != "AXMenuBarItem" or item in seen:
            continue
        seen.add(item)
        name = name_of(item)
        if name:
            yield item, "AXMenuBarItem", name, False
        if read(item, "AXSelected") is True:
            menus.extend(child for child in _children(item)
                         if read(child, "AXRole") == "AXMenu")
    for child in _children(app):
        if read(child, "AXRole") == "AXMenu":
            menus.append(child)
    for menu in menus:
        yield from visit(menu, True)


def menu_open(app):
    """Whether `app` has a menu open: one of its menu bar's, or a context
    menu, which is a child of the app."""
    bar = read(app, "AXMenuBar")
    for item in _children(bar) if bar is not None else ():
        if read(item, "AXSelected") is True:
            return True
    return any(read(child, "AXRole") == "AXMenu" for child in _children(app))


def _menu_may_be_open(app):
    """Whether a walk of the app's window may still have an open menu to
    come. A menu opened from a pop-up button is inside the window, found only
    by walking it, but while any menu is open macOS names no focused
    window."""
    return read(app, "AXFocusedWindow") is None or menu_open(app)


def read_window(window, app, scope=None, containing=None, limit=MOST_LISTED):
    """What is actionable in the window, numbered from 1 in reading order,
    as a `reading.Controls`, narrowed to `scope` and to what mentions
    `containing`. Static text is left out: the user's own screen reader reads
    the words, and `read_text` gives them to Claude."""
    if not alive(window):
        raise AxError("the window has closed")
    window_frame = frame(window)
    found = Controls(scope, containing, limit)
    # Asked once the reading is cut: the menu's controls come last, so the
    # walk goes on for them.
    menu = None
    for element, role, name, popup in _numbered(window, app):
        index = found.number(role, name, element, popup)
        if index is None:
            if found.cut:
                if menu is None:
                    menu = _menu_may_be_open(app)
                if not menu:
                    break
            continue
        focused = read(element, "AXFocused") is True
        caret = (_caret_line(element)
                 if focused and role in ("AXTextArea", "AXTextField") else None)
        box = _box(element, window_frame)
        # Menus sit outside the window, so the window's edges say nothing
        # about whether they can be seen.
        outside = popup or role == "AXMenuBarItem"
        found.add(Control(
            index, name, role, role_words(element, role),
            read(element, "AXEnabled") is not False,
            offscreen=(not outside and box is None
                       and frame(element) is not None),
            shortcut=_shortcut(element) if role == "AXMenuItem" else "",
            help_text=one_line(_text(read(element, "AXHelp")),
                               _LINE_VALUE_LIMIT),
            automation_id=_text(read(element, "AXIdentifier")),
            focused=focused, caret_line=caret, box=box,
            state=_state_words(element, role), identity=element,
            popup=popup))
    return found


class Renumbered(AxError):
    """The number now names a different control from the one the reading
    gave it to."""


def _naming(role, name, element=None):
    words = (role_words(element, role) if element is not None
             else role[2:].lower())
    return f"{words} '{name}'" if name else f"an unnamed {words}"


def element_at(window, app, index, expect=None):
    """The element the reading numbered `index`, found again. `expect` is
    the (role, name) the reading gave that number.

    A CONTROL THAT HAS ONLY MOVED IS FOLLOWED. System Settings adds and drops
    a control between one walk and the next, which shifts every number after
    it. When the number now names something else, the control is searched
    for in the whole walk, and if exactly one matches `expect` that is the
    one returned. Two matches, or none, are refused, as on Windows
    (`win.selfdrive.uia._with_element`)."""
    walked = []
    for element, role, name, _popup in _numbered(window, app):
        walked.append((element, role, name))
        if len(walked) == index and (
                expect is None or same_control(expect, role, name)):
            return element
    if expect is None:
        raise Renumbered(f"there is no number {index} in the window now. "
                         f"Look again.")
    matches = [element for element, role, name in walked
               if same_control(expect, role, name)]
    if len(matches) == 1:
        return matches[0]
    if index <= len(walked):
        element, role, name = walked[index - 1]
        now = f"is now {_naming(role, name, element)}"
    else:
        now = "there is no such number now"
    where = ("there are several of those now" if matches
             else "it is not in the window any more")
    raise Renumbered(
        f"number {index} was {_naming(*expect)} when you last looked, {now}, "
        f"and {where}. Look again and use the new number.")


def _line_for(element, containing=None):
    """One element as a line of a window reading, and the name it carried. A
    long value is shortened to the part that holds `containing`."""
    role = read(element, "AXRole")
    if role in _TEXTUAL:
        words = one_line(_text(read(element, "AXValue")) or name_of(element))
        return words, words
    if role == "AXImage":
        name = name_of(element)
        return (f"image '{name}'", name) if name else ("", "")
    if role not in NUMBERED or role == "AXWebArea":
        return "", ""
    name = name_of(element)
    value = value_text(element)
    if not name and not value:
        return "", ""
    line = role_words(element, role)
    if name:
        line += f" '{name}'"
    if value and value != name:
        shown = shortened(one_line(value), _LINE_VALUE_LIMIT, containing)
        line += f", showing '{shown}'"
    return line, name


def _held_by(element, holder):
    """Whether `holder` contains `element`, at most `_HOLDER_DEPTH` levels
    up."""
    for _ in range(_HOLDER_DEPTH):
        element = read(element, "AXParent")
        if element is None or element == holder:
            return element is not None
    return False


def read_text(window, containing=None, limit=WINDOW_TEXT_LIMIT):
    """The words in the window, as (lines, cut), `cut` True when the reading
    stopped with more to come: at `limit` characters, or at `_WALK_LIMIT`
    elements.

    A LINK AND THE TEXT INSIDE IT ARE ONE LINE: a web link's words are a
    static text child repeating its name, so a line that repeats the name
    before it is dropped when that one HOLDS it. Two side by side are two: a
    table's row of "0", "0", "5" is three cells."""
    if not alive(window):
        raise AxError("the window has closed")
    found = WindowText(limit, containing)
    # The last element that gave a line, and its name, or its line for want
    # of one.
    previous = holder = None
    # One past the limit, so reaching it shows there was more.
    for walked, element in enumerate(walk_all(window, _WALK_LIMIT + 1)):
        if walked == _WALK_LIMIT:
            return found.lines, True
        line, name = _line_for(element, containing)
        if not line or (line == previous and _held_by(element, holder)):
            continue
        previous, holder = name or line, element
        if not found.add(line):
            break
    return found.lines, found.cut


def describe_whole(element, limit=CONTROL_TEXT_LIMIT):
    """Everything one control holds, for reading it by number: up to `limit`
    characters of its value, and of its text."""
    role = read(element, "AXRole") or ""
    name = name_of(element)
    words = role_words(element, role)
    lines = [f"{words} '{name}'" if name else words]
    if _secure(element):
        lines.append("It is a password field, so what is in it is not read.")
        return "\n".join(lines)
    value = value_text(element)
    if value:
        lines.append(f"Value: {value[:limit]}")
        if len(value) > limit:
            lines.append(CUT_SHORT)
    # The text inside any control, not only a web page's: a row's name is cut
    # at `_ROW_TEXT_PARTS` cells, so its full reading is the only place the
    # rest of them are heard.
    text, cut = read_text(element, limit=limit)
    if text and text[0] == _line_for(element)[0]:
        text = text[1:]
    if text and "\n".join(text).strip() not in (name, value):
        lines.append("Text: " + "\n".join(text))
        if cut:
            lines.append(CUT_SHORT)
    if len(lines) == 1:
        lines.append("It holds no text beyond its name.")
    return "\n".join(lines)


def _region_label(element):
    role = read(element, "AXRole") or ""
    kind = ("dialog" if role == "AXSheet"
            or read(element, "AXSubrole") in _WEB_DIALOGS
            else role_words(element, role))
    name = name_of(element)
    return f"the {kind} '{name}'" if name else f"the {kind}"


def _focused_region(window, app):
    """The nearest region around the focused element, or None when focus is
    not in this window or nothing but the window holds it. The walk up has
    to reach the window, or focus elsewhere in the app would narrow this
    reading to part of another window."""
    element = read(app, "AXFocusedUIElement")
    region = None
    for _ in range(_ANCESTOR_DEPTH):
        if element is None:
            return None
        if element == window:
            return region
        if region is None and read(element, "AXRole") in _REGIONS:
            region = element
        element = read(element, "AXParent")
    return None


def _topmost_sheet(window):
    """The sheet in front, or else a web page's open dialog, which is a group
    inside the page rather than a sheet of the window."""
    sheets = [child for child in _children(window)
              if read(child, "AXRole") == "AXSheet"]
    if sheets:
        return sheets[-1]
    dialogs = [element for element in walk_all(window)
               if read(element, "AXRole") == "AXGroup"
               and read(element, "AXSubrole") in _WEB_DIALOGS]
    return dialogs[-1] if dialogs else None


def scope_in(window, app, within):
    """The part of the window named by `within`, as a `Scope`, or None when
    the window has no such part. A Mac dialog that is a window of its own,
    rather than a sheet, is listed as a target of its own."""
    region = (_topmost_sheet(window) if within == "dialog"
              else _focused_region(window, app))
    if region is None:
        return None
    return Scope(_region_label(region), set(walk_all(region)))
