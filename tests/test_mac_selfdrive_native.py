"""The Mac's acting channel choosing how to operate a numbered control
(`mac/selfdrive/native`), over made-up elements: nothing here touches an
app."""

import pytest


pytest.importorskip("ApplicationServices")

from mac.selfdrive import ax, native
from mac.selfdrive.desktop import _Window
from selfdrive.channel import Target


class Element:
    def __init__(self, role, actions=(), settable=(), **attrs):
        self.attrs = {"AXRole": role, "AXRoleDescription": role[2:].lower(),
                      **attrs}
        self.actions = set(actions)
        self.settable = set(settable)
        self.done = []


@pytest.fixture
def channel(monkeypatch):
    made = native.NativeChannel()
    monkeypatch.setattr(ax, "read", lambda e, a: e.attrs.get(a)
                        if isinstance(e, Element) else None)
    monkeypatch.setattr(ax, "alive", lambda e: True)
    monkeypatch.setattr(native, "_actions", lambda e: e.actions)
    monkeypatch.setattr(native, "_settable", lambda e, a: a in e.settable)
    monkeypatch.setattr(made, "_verdict", lambda w, b, what: what)
    monkeypatch.setattr(made, "_witness", lambda w: None)

    def perform(e, action):
        e.done.append(action)
        return ax.ax.kAXErrorSuccess

    def set_value(e, attribute, value):
        e.done.append((attribute, value))
        e.attrs[attribute] = value
        return ax.ax.kAXErrorSuccess

    monkeypatch.setattr(ax.ax, "AXUIElementPerformAction", perform)
    monkeypatch.setattr(ax.ax, "AXUIElementSetAttributeValue", set_value)
    return made


def _aim(channel, monkeypatch, element):
    channel._windows["1"] = _Window(1, Element("AXApplication"),
                                    Element("AXWindow"))
    channel._numbered["1"] = {1: (element.attrs["AXRole"], "x")}
    monkeypatch.setattr(ax, "element_at", lambda *a, **k: element)
    return Target("1", "Window")


def test_a_button_is_pressed(channel, monkeypatch):
    button = Element("AXButton", actions={"AXPress", "AXShowMenu"},
                     AXTitle="Save")
    channel.activate(_aim(channel, monkeypatch, button), 1)
    assert button.done == ["AXPress"]


def test_a_row_with_no_press_is_chosen_by_selecting_it(channel, monkeypatch):
    row = Element("AXRow", settable={"AXSelected"}, AXSelected=False,
                  AXTitle="Wi-Fi")
    result = channel.activate(_aim(channel, monkeypatch, row), 1)
    assert row.done == [("AXSelected", True)]
    assert result.landed and "now selected" in result.detail


def test_a_grid_row_that_takes_no_focus_puts_focus_in_its_first_cell(
        channel, monkeypatch):
    cell = Element("AXCell", settable={"AXFocused"})
    row = Element("AXRow", settable={"AXSelected"}, AXSelected=False,
                  AXTitle="Ben, 7, 15", AXChildren=[cell])
    monkeypatch.setattr(native, "_own_state", lambda e: (None,))
    result = channel.activate(_aim(channel, monkeypatch, row), 1)
    assert cell.done == [("AXFocused", True)]
    assert result.landed and "first cell" in result.detail


def test_an_unavailable_control_is_left_alone(channel, monkeypatch):
    button = Element("AXButton", actions={"AXPress"}, AXEnabled=False)
    with pytest.raises(native.ChannelError):
        channel.activate(_aim(channel, monkeypatch, button), 1)
    assert button.done == []


def test_a_field_that_shows_something_else_did_not_take_the_text(
        channel, monkeypatch):
    field = Element("AXTextField", settable={"AXValue"}, AXValue="")
    monkeypatch.setattr(native, "_SETTLE_FOR", 0)
    monkeypatch.setattr(ax, "value_text", lambda e: "old")
    result = channel.set_field(_aim(channel, monkeypatch, field), 1, "new")
    assert result.landed is False and "'old'" in result.detail


class Extra:
    def __init__(self, label, items):
        self.label = label
        self.element = Element("AXMenuBarItem")
        self.pid = 42
        self.items = items


def _extra_channel(monkeypatch, extra, opens_on):
    """A channel whose menu bar holds `extra`, where pressing the element
    named `opens_on` shows a window."""
    made = native.NativeChannel()
    pressed = []
    monkeypatch.setattr(native.menu_extras, "find",
                        lambda label: extra if label == extra.label else None)
    monkeypatch.setattr(native.menu_extras, "open_menu",
                        lambda e: "menu" if extra.items else None)
    monkeypatch.setattr(native.menu_extras, "menu_items",
                        lambda menu: {name: name for name in extra.items})
    monkeypatch.setattr(made, "_all_windows", lambda: set())
    monkeypatch.setattr(ax.ax, "AXUIElementPerformAction",
                        lambda e, action: pressed.append(e) or 0)
    monkeypatch.setattr(made, "_shown", lambda pid, before, wait: (
        (Element("AXWindow", AXTitle="Main"), "opened")
        if opens_on in pressed else None))
    monkeypatch.setattr(native, "_MENU_WAIT", 0)
    monkeypatch.setattr(made, "_target_of",
                        lambda e: Target("2", e.attrs.get("AXTitle"), "Notes"))
    return made, pressed


def _focused(monkeypatch, field):
    monkeypatch.setattr(native, "_PASTE_WAIT", 0.05)
    monkeypatch.setattr(native, "_FOCUS_POLL", 0.01)
    monkeypatch.setattr(ax, "value_text", lambda e: e.attrs.get("AXValue"))
    return Element("AXApplication", AXFocusedUIElement=field)


def test_text_is_put_in_without_keys_when_the_field_takes_it(
        channel, monkeypatch):
    field = Element("AXTextArea", settable={"AXSelectedText"}, AXValue="")
    monkeypatch.setattr(ax.ax, "AXUIElementSetAttributeValue",
                        lambda e, a, v: e.attrs.update(AXValue=v) or 0)
    assert channel._insert("This line", _focused(monkeypatch, field))


def test_a_field_that_cannot_take_inserted_text_is_reported(
        channel, monkeypatch):
    field = Element("AXTextArea", AXValue="")
    assert not channel._insert("This line", _focused(monkeypatch, field))


def test_inserted_text_the_field_does_not_show_is_reported(
        channel, monkeypatch):
    field = Element("AXTextArea", settable={"AXSelectedText"}, AXValue="")
    assert not channel._insert("This line", _focused(monkeypatch, field))


class Gone:
    """A `Focus` reading whose element has since been rebuilt."""

    def __init__(self, role, name):
        self.element = Element(role)
        self.ax_role, self.name = role, name


def _window_holding(channel, monkeypatch, *children):
    window = Element("AXWindow", AXChildren=list(children))
    channel._windows["1"] = _Window(1, Element("AXApplication"), window)
    monkeypatch.setattr(ax, "alive", lambda e: e is window or e in children)
    monkeypatch.setattr(native, "_SETTLE_FOR", 0)
    return Target("1", "Window")


def test_focus_goes_back_to_the_same_element(channel, monkeypatch):
    field = Element("AXTextField", AXTitle="To")
    target = _window_holding(channel, monkeypatch, field)
    focus = Gone("AXTextField", "To")
    focus.element = field
    assert channel.refocus(target, focus)
    assert field.done == [("AXFocused", True)]


def test_a_rebuilt_control_is_found_by_role_and_name(channel, monkeypatch):
    field = Element("AXTextField", AXTitle="To")
    target = _window_holding(channel, monkeypatch, Element("AXButton"), field)
    assert channel.refocus(target, Gone("AXTextField", "To"))
    assert field.done == [("AXFocused", True)]


def test_two_controls_with_the_same_name_are_not_guessed_between(
        channel, monkeypatch):
    first = Element("AXTextField", AXTitle="To")
    second = Element("AXTextField", AXTitle="To")
    target = _window_holding(channel, monkeypatch, first, second)
    assert not channel.refocus(target, Gone("AXTextField", "To"))
    assert first.done == second.done == []


def _closing(channel, monkeypatch, front):
    """A target whose window has closed, with `front` as its app's focused
    window afterwards."""
    panel = Element("AXWindow")
    app = Element("AXApplication", AXFocusedWindow=front)
    monkeypatch.setattr(ax, "alive", lambda e: e is not panel)
    monkeypatch.setattr(native, "_SETTLE_FOR", 0)
    monkeypatch.setattr(channel, "_target_of",
                        lambda e: Target("2", e.attrs.get("AXTitle"), "App"))
    return _Window(1, app, panel)


def test_a_window_in_front_after_the_target_closes_becomes_the_target(
        channel, monkeypatch):
    document = Element("AXWindow", AXTitle="Untitled")
    window = _closing(channel, monkeypatch, document)
    result = channel._closed(window, "pressed New Document")
    assert result.landed
    assert result.opened.name == "Untitled"
    assert "Untitled is in front" in result.detail


def test_a_closed_target_with_nothing_in_front_is_only_reported(
        channel, monkeypatch):
    window = _closing(channel, monkeypatch, None)
    result = channel._closed(window, "pressed Cancel")
    assert result.opened is None
    assert result.detail == "pressed Cancel, and the window closed."


def test_a_menu_bar_icon_that_opens_a_window_needs_no_menu(monkeypatch):
    extra = Extra("Notes", [])
    made, pressed = _extra_channel(monkeypatch, extra, extra.element)
    result = made.open_from_tray("Notes")
    assert result.landed is True and pressed == [extra.element]


def test_a_menu_bar_menu_is_opened_through_its_open_item(monkeypatch):
    extra = Extra("Notes", ["Preferences", "Open Notes", "Quit"])
    made, pressed = _extra_channel(monkeypatch, extra, "Open Notes")
    result = made.open_from_tray("Notes")
    assert result.landed is True
    assert pressed == [extra.element, "Open Notes"]


def test_a_menu_with_no_open_item_is_closed_and_reported(monkeypatch):
    extra = Extra("Notes", ["Preferences", "Quit"])
    made, pressed = _extra_channel(monkeypatch, extra, "nothing")
    result = made.open_from_tray("Notes")
    assert result.landed is None and "Preferences, Quit" in result.detail
    assert pressed == [extra.element, "menu"]



class _Reading:
    """A focus reading as `focus_left` compares it."""

    def __init__(self, element, role, name):
        self.element, self.role, self.name = element, role, name

    def same_control(self, other):
        return other is not None and self.element == other.element


def test_a_turn_reads_focus_in_full_only_once_it_leaves_the_field(
        channel, monkeypatch):
    from mac.selfdrive import desktop

    field = _Reading(Element("AXTextField"), "edit", "Code")
    app = Element("AXApplication", AXFocusedUIElement=field.element)
    channel._windows["1"] = _Window(1, app, Element("AXWindow"))
    target = Target("1", "Window")
    monkeypatch.setattr(desktop, "_front_pid", lambda: 1)
    button = _Reading(Element("AXButton"), "button", "Submit")
    full = []

    def focus_now(_target):
        full.append(1)
        return button

    monkeypatch.setattr(channel, "focus_now", focus_now)

    assert channel.focus_left(target, field) is None
    assert full == []
    app.attrs["AXFocusedUIElement"] = button.element
    assert channel.focus_left(target, field) is button
    assert full == [1]


def test_a_turn_behind_another_app_has_not_ended(channel, monkeypatch):
    from mac.selfdrive import desktop

    field = _Reading(Element("AXTextField"), "edit", "Code")
    app = Element("AXApplication", AXFocusedUIElement=Element("AXButton"))
    channel._windows["1"] = _Window(1, app, Element("AXWindow"))
    monkeypatch.setattr(desktop, "_front_pid", lambda: 2)
    assert channel.focus_left(Target("1", "Window"), field) is None


def _opening(channel, monkeypatch, front, before):
    """A target window still open, with `front` as its app's focused window
    after the action and `before` the app's windows before it."""
    document = Element("AXWindow", AXTitle="Untitled")
    app = Element("AXApplication", AXFocusedWindow=front)
    monkeypatch.setattr(channel, "_target_of",
                        lambda e: Target("2", e.attrs.get("AXTitle"), "App"))
    window = _Window(1, app, document)
    return window, (None, (), None, frozenset(before) | {document})


def test_a_window_an_action_opens_in_front_becomes_the_target(
        channel, monkeypatch):
    """Command+N in TextEdit: the new document has the keyboard, and a drive
    left on the old one acts there."""
    second = Element("AXWindow", AXTitle="Untitled 2")
    window, before = _opening(channel, monkeypatch, second, ())
    result = channel._opened(window, before, "pressed cmd+n")
    assert result.landed and result.opened.name == "Untitled 2"
    assert "now the target" in result.detail


def test_a_window_that_was_already_open_is_not_taken_as_opened(
        channel, monkeypatch):
    other = Element("AXWindow", AXTitle="Notes")
    window, before = _opening(channel, monkeypatch, other, (other,))
    assert channel._opened(window, before, "pressed tab") is None


def test_the_target_still_in_front_opened_nothing(channel, monkeypatch):
    window, before = _opening(channel, monkeypatch, None, ())
    window.app.attrs["AXFocusedWindow"] = window.element
    assert channel._opened(window, before, "pressed tab") is None


@pytest.mark.parametrize("front_is, subrole, answer", [
    ("target", "AXStandardWindow", True),
    # A dialog that is a window of its own is the target's.
    ("other", "AXDialog", True),
    # Another document of the same app is not.
    ("other", "AXStandardWindow", False),
])
def test_only_the_target_or_its_apps_dialog_counts_as_in_front(
        channel, monkeypatch, front_is, subrole, answer):
    document = Element("AXWindow", AXSubrole="AXStandardWindow")
    other = Element("AXWindow", AXSubrole=subrole)
    focused = document if front_is == "target" else other
    channel._windows["1"] = _Window(1, Element("AXApplication"), document)
    monkeypatch.setattr(channel, "_front",
                        lambda: (1, Element("AXApplication"), focused))
    assert channel.is_front(Target("1", "Untitled")) is answer


# ---- a web page's controls ---------------------------------------------------

def test_a_password_set_is_not_called_a_failure(channel, monkeypatch):
    """A password field never shows what is in it."""
    field = Element("AXTextField", settable=("AXValue",),
                    AXSubrole="AXSecureTextField", AXTitle="Password")
    target = _aim(channel, monkeypatch, field)
    monkeypatch.setattr(ax, "value_text", lambda e: "")
    monkeypatch.setattr(native, "_SETTLE_FOR", 0)
    result = channel.set_field(target, 1, "secret")
    assert result.landed is None
    assert "cannot be read back" in result.detail


def test_a_slider_that_ignores_its_value_is_moved_by_its_steps(channel,
                                                               monkeypatch):
    slider = Element("AXSlider", actions=("AXIncrement", "AXDecrement"),
                     settable=("AXValue",), AXTitle="Brightness", AXValue=50)
    target = _aim(channel, monkeypatch, slider)
    monkeypatch.setattr(native, "_SETTLE_FOR", 0)
    monkeypatch.setattr(ax, "value_text",
                        lambda e: str(e.attrs["AXValue"]))

    def perform(e, action):
        e.attrs["AXValue"] += 10 if action == "AXIncrement" else -10
        return ax.ax.kAXErrorSuccess

    def ignore(e, attribute, value):
        return ax.ax.kAXErrorSuccess

    monkeypatch.setattr(ax.ax, "AXUIElementPerformAction", perform)
    monkeypatch.setattr(ax.ax, "AXUIElementSetAttributeValue", ignore)
    result = channel.set_field(target, 1, "70")
    assert slider.attrs["AXValue"] == 70
    assert result.landed and "by its steps" in result.detail


# ---- AppKit's controls -------------------------------------------------------

def test_a_slider_is_given_a_number_not_text():
    assert native._typed_value("AXSlider", "70") == 70.0
    assert native._typed_value("AXSlider", "loud") is None
    assert native._typed_value("AXTextField", "70") == "70"
    assert native._reads_as("70", "70.0") and not native._reads_as("7", "70")


def test_a_combo_box_opens_by_its_button_and_closes_by_expanded(
        channel, monkeypatch):
    button = Element("AXButton", actions=("AXPress",))
    combo = Element("AXComboBox", actions=("AXConfirm",),
                    settable=("AXExpanded",), AXTitle="Colour",
                    AXExpanded=False, AXChildren=[button])
    target = _aim(channel, monkeypatch, combo)
    channel.activate(target, 1)
    assert button.done == ["AXPress"] and combo.done == []
    combo.attrs["AXExpanded"] = True
    channel.activate(target, 1)
    assert combo.done == [("AXExpanded", False)]


def test_a_combo_box_option_is_chosen_not_confirmed(channel, monkeypatch):
    option = Element("AXTextField", actions=("AXConfirm",),
                     settable=("AXSelected",), AXValue="Blue")
    target = _aim(channel, monkeypatch, option)
    channel._numbered["1"] = {1: (ax.OPTION, "Blue")}
    result = channel.activate(target, 1)
    assert option.done[0] == ("AXSelected", True)
    assert "option 'Blue'" in result.detail


def test_a_steppers_field_is_set_by_its_steppers_steps(channel, monkeypatch):
    field = Element("AXTextField", settable=("AXValue", "AXSelectedText"),
                    AXTitle="Quantity", AXValue="3")
    stepper = Element("AXIncrementor", actions=("AXIncrement", "AXDecrement"),
                      AXTitle="Quantity", AXValue=3.0)
    field.attrs["AXParent"] = Element("AXGroup", AXChildren=[field, stepper])
    target = _aim(channel, monkeypatch, field)
    monkeypatch.setattr(ax, "value_text", lambda e: e.attrs.get("AXValue"))

    def step(e, action):
        e.done.append(action)
        e.attrs["AXValue"] += 1 if action == "AXIncrement" else -1
        field.attrs["AXValue"] = str(int(e.attrs["AXValue"]))
        return ax.ax.kAXErrorSuccess

    monkeypatch.setattr(ax.ax, "AXUIElementPerformAction", step)
    result = channel.set_field(target, 1, "5")
    assert stepper.done == ["AXIncrement", "AXIncrement"]
    assert field.done == [] and result.landed


def test_a_browser_window_is_known_by_the_address_its_page_shows(channel):
    from AppKit import NSURL
    page = Element("AXWebArea",
                   AXURL=NSURL.URLWithString_("http://127.0.0.1:8765/form.html"))
    window = Element("AXWindow", AXChildren=[Element("AXGroup",
                                                     AXChildren=[page])])
    assert native._shows_address(
        window, NSURL.URLWithString_("http://127.0.0.1:8765/form.html"))
    assert not native._shows_address(
        window, NSURL.URLWithString_("http://127.0.0.1:8765/other.html"))
