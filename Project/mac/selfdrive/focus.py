"""Where keyboard focus is in another app, read through the accessibility
API: the Mac counterpart of `win/selfdrive/uia.Focus`, with the same names
the shared drive logic reads (`role`, `value`, `describe`, `same_control`,
`is_on`)."""

from . import ax


# The shared logic's words for a control a caret moves in
# (`approval._CARET_ROLES`), by AX role.
_SHARED_ROLES = {"AXTextField": "edit", "AXTextArea": "edit",
                 "AXComboBox": "edit", "AXWebArea": "document"}
# How much of a value a description quotes.
_VALUE_LIMIT = 80


def _range(element):
    """The element's selection as (start, length), or None."""
    value = ax.read(element, "AXSelectedTextRange")
    if value is None:
        return None
    ok, found = ax.ax.AXValueGetValue(value, ax.ax.kAXValueCFRangeType, None)
    # PyObjC hands a CFRange back as a (location, length) tuple.
    return tuple(found) if ok else None


def naming(element):
    """An element as VoiceOver names it: its role, then its name."""
    role = ax.read(element, "AXRole") or ""
    name = ax.name_of(element)
    words = ax.role_words(element, role)
    return f"{words} '{name}'" if name else words


class Focus:
    """The focused element of an app, read once."""

    def __init__(self, element):
        self.element = element
        self.ax_role = ax.read(element, "AXRole") or ""
        self.role = _SHARED_ROLES.get(self.ax_role) or ax.role_words(
            element, self.ax_role)
        self.name = ax.name_of(element)
        self.value = ax.value_text(element)
        self.selection = _range(element)
        self.state = ax._state_words(element, self.ax_role)

    @classmethod
    def of(cls, app):
        """The app's focus, or None when it has none or does not say."""
        element = ax.read(app, "AXFocusedUIElement")
        return cls(element) if element is not None else None

    def describe(self):
        text = naming(self.element)
        if self.value and self.ax_role in _SHARED_ROLES:
            text += f", showing '{ax.one_line(self.value, _VALUE_LIMIT)}'"
        elif self.ax_role in _SHARED_ROLES and self.ax_role != "AXWebArea":
            text += ", empty"
        return text

    def same_control(self, other):
        return other is not None and self.element == other.element

    def is_on(self, signature):
        """Whether this is the control a reading numbered as `signature`, an
        (AX role, name) pair."""
        return (self.ax_role, self.name) == tuple(signature)

    def changes_from(self, before):
        """How the same element changed since `before`, as words."""
        changes = []
        if self.value != before.value:
            changes.append("its text changed")
        if self.selection != before.selection:
            changes.append("the caret or selection moved")
        if self.state != before.state:
            changes.append(f"it is now {self.state}" if self.state
                           else "its state changed")
        return changes
