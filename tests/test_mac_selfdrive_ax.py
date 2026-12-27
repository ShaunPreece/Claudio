"""The Mac's reading of another app's window (`mac/selfdrive/ax`), over a
made-up accessibility tree: nothing here reads a real app."""

import pytest


pytest.importorskip("ApplicationServices")

from mac.selfdrive import ax


class Element:
    """An accessibility element: its attributes, children and frame."""

    def __init__(self, role, children=(), frame=(10, 10, 20, 20), **attrs):
        self.attrs = {"AXRole": role, **attrs}
        self.attrs["AXChildren"] = list(children)
        for child in children:
            child.attrs.setdefault("AXParent", self)
        self.frame = frame


@pytest.fixture(autouse=True)
def fake_tree(monkeypatch):
    monkeypatch.setattr(ax, "read", lambda element, attribute:
                        element.attrs.get(attribute))
    monkeypatch.setattr(ax, "frame", lambda element: element.frame)
    monkeypatch.setattr(ax, "alive", lambda element: True)


def _window(*children, app_children=()):
    window = Element("AXWindow", children, frame=(0, 0, 400, 300),
                     AXTitle="Editor")
    return window, Element("AXApplication", app_children)


def _names(found):
    return [(item.index, item.role, item.name) for item in found]


def test_an_unnamed_control_is_kept_only_with_a_size_or_as_a_field():
    window, app = _window(
        Element("AXButton", AXTitle="Save", AXRoleDescription="button"),
        Element("AXButton", frame=None, AXRoleDescription="button"),
        Element("AXTextField", frame=None, AXRoleDescription="text field"),
        Element("AXStaticText", AXValue="Saved"))
    assert _names(ax.read_window(window, app)) == [
        (1, "button", "Save"), (2, "text field", "")]


def test_an_open_menu_is_numbered_after_the_window_and_marked():
    menu = Element("AXMenu", [Element("AXMenuItem", AXTitle="Copy",
                                      AXRoleDescription="menu item")])
    popup = Element("AXPopUpButton", [menu], AXTitle="Size",
                    AXRoleDescription="pop up button")
    window, app = _window(popup, Element("AXButton", AXTitle="OK",
                                         AXRoleDescription="button"))
    found = ax.read_window(window, app)
    assert _names(found) == [(1, "pop up button", "Size"), (2, "button", "OK"),
                             (3, "menu item", "Copy")]
    assert [item.popup for item in found] == [False, False, True]


def test_a_control_listing_itself_as_its_own_child_ends_no_reading():
    stepper = Element("AXIncrementor")
    stepper.attrs["AXChildren"] = [stepper]
    date = Element("AXDateTimeArea", [stepper], AXTitle="Delivery date",
                   AXRoleDescription="date time area")
    window, app = _window(date, Element("AXButton", AXTitle="OK",
                                        AXRoleDescription="button"))
    assert _names(ax.read_window(window, app)) == [
        (1, "date time area", "Delivery date"), (2, "button", "OK")]
    assert len(list(ax.walk_all(stepper))) == 1


def test_a_number_naming_another_control_now_is_refused():
    window, app = _window(Element("AXButton", AXTitle="Delete",
                                  AXRoleDescription="button"))
    with pytest.raises(ax.Renumbered):
        ax.element_at(window, app, 1, ("AXButton", "Save"))
    assert ax.element_at(window, app, 1, ("AXButton", "Delete")) is not None


def _button(title):
    return Element("AXButton", AXTitle=title, AXRoleDescription="button")


def test_a_control_that_moved_is_followed():
    # A control appearing above it shifts its number, as System Settings does.
    enable = _button("Enable")
    window, app = _window(_button("Minimise"), _button("Help"), enable)
    assert ax.element_at(window, app, 2, ("AXButton", "Enable")) is enable


def test_an_unnamed_control_that_moved_is_followed_when_it_is_the_only_one():
    switch = Element("AXCheckBox", AXSubrole="AXSwitch", AXValue=0,
                     AXRoleDescription="switch")
    window, app = _window(_button("Help"), switch)
    assert ax.element_at(window, app, 1, ("AXCheckBox", "")) is switch


def test_a_control_that_moved_is_refused_when_two_match():
    window, app = _window(_button("Help"), _button("Delete"),
                          _button("Delete"))
    with pytest.raises(ax.Renumbered, match="several"):
        ax.element_at(window, app, 1, ("AXButton", "Delete"))


def test_a_control_that_has_gone_is_refused_and_both_are_named():
    window, app = _window(_button("Help"))
    with pytest.raises(ax.Renumbered) as refused:
        ax.element_at(window, app, 1, ("AXButton", "Enable"))
    message = str(refused.value)
    assert "button 'Enable'" in message and "button 'Help'" in message
    assert "not in the window any more" in message


def test_a_password_is_never_read():
    field = Element("AXTextField", AXSubrole="AXSecureTextField",
                    AXValue="hunter2", AXTitle="Password",
                    AXRoleDescription="secure text field")
    window, app = _window(field)
    assert "hunter2" not in ax.read_window(window, app)[0].describe()
    assert "hunter2" not in ax.describe_whole(field)


def test_a_web_view_saying_every_element_is_collapsed_is_not_repeated():
    button = Element("AXButton", AXTitle="Copy", AXExpanded=False,
                     AXRoleDescription="button")
    popup = Element("AXPopUpButton", AXTitle="Size", AXExpanded=False,
                    AXRoleDescription="pop up button")
    window, app = _window(button, popup)
    found = ax.read_window(window, app)
    assert found[0].state == "" and found[1].state == "closed"


def test_a_link_and_the_text_inside_it_are_one_line():
    link = Element("AXLink", [Element("AXStaticText", AXValue="Home")],
                   AXTitle="Home", AXRoleDescription="link")
    window, _app = _window(link, Element("AXStaticText", AXValue="Welcome"))
    assert ax.read_text(window) == (["link 'Home'", "Welcome"], False)


def test_cells_that_say_the_same_are_all_read():
    window, _app = _window(*[Element("AXStaticText", AXValue=words)
                             for words in ("0", "0", "5")])
    assert ax.read_text(window) == (["0", "0", "5"], False)


def test_a_row_read_in_full_gives_every_cell_its_name_leaves_out():
    cells = [Element("AXCell", [Element("AXStaticText", AXValue=words)])
             for words in ("Tea", "10", "10", "10")]
    row = Element("AXRow", cells, AXRoleDescription="row")
    assert ax.name_of(row) == "Tea, 10, 10"
    assert ax.describe_whole(row) == "row 'Tea, 10, 10'\nText: Tea\n10\n10\n10"


def test_a_button_read_in_full_does_not_repeat_its_name():
    button = Element("AXButton", [Element("AXStaticText", AXValue="Send")],
                     AXTitle="Send", AXRoleDescription="button")
    assert ax.describe_whole(button) == (
        "button 'Send'\nIt holds no text beyond its name.")


def test_a_control_past_the_limit_is_found_by_its_words():
    window, app = _window(*[_button(f"Row {n}") for n in range(1, 10)])
    found = ax.read_window(window, app, containing="row 9", limit=2)
    assert _names(found) == [(9, "button", "Row 9")] and not found.cut
    assert ax.read_window(window, app, limit=2).cut


def test_a_long_window_leaves_room_for_its_open_menu():
    menu = Element("AXMenu", [Element("AXMenuItem", AXTitle="Copy",
                                      AXRoleDescription="menu item")])
    popup = Element("AXPopUpButton", [menu], AXTitle="Size",
                    AXRoleDescription="pop up button")
    window, app = _window(popup, *[_button(f"Row {n}") for n in range(2, 6)])
    found = ax.read_window(window, app, limit=2)
    assert _names(found) == [(1, "pop up button", "Size"),
                             (2, "button", "Row 2"), (6, "menu item", "Copy")]
    assert found.cut and found.menu == [6]


def test_words_far_into_a_long_value_are_found_and_shown():
    window, _app = _window(Element(
        "AXTextArea", AXTitle="Log", AXValue="word " * 100 + "Error 5 here",
        AXRoleDescription="text entry area"))
    lines, _cut = ax.read_text(window, containing="error 5")
    assert "Error 5 here" in lines[0]


def test_a_reading_past_its_limit_says_it_was_cut():
    window, _app = _window(*[Element("AXStaticText", AXValue=f"line {n}")
                             for n in range(10)])
    lines, cut = ax.read_text(window, limit=15)
    assert cut and lines == ["line 0", "line 1"]


def test_a_reading_that_stops_at_the_walk_limit_says_it_was_cut(monkeypatch):
    window, _app = _window(*[Element("AXStaticText", AXValue=f"line {n}")
                             for n in range(10)])
    # The window itself is the first element walked.
    monkeypatch.setattr(ax, "_WALK_LIMIT", 11)
    assert ax.read_text(window)[1] is False
    monkeypatch.setattr(ax, "_WALK_LIMIT", 10)
    assert ax.read_text(window, containing="line 9") == ([], True)


def test_a_menu_items_key_is_said_with_its_modifiers():
    item = Element("AXMenuItem", AXMenuItemCmdChar="s",
                   AXMenuItemCmdModifiers=1)
    assert ax._shortcut(item) == "Shift+Command+S"


def test_a_control_outside_the_window_is_scrolled_out_of_view():
    below = Element("AXButton", frame=(10, 900, 20, 20), AXTitle="More",
                    AXRoleDescription="button")
    window, app = _window(below)
    found = ax.read_window(window, app)[0]
    assert found.offscreen and found.box is None


def test_focus_narrows_to_the_nearest_region_inside_the_window():
    field = Element("AXTextField", AXTitle="To", AXRoleDescription="text field")
    group = Element("AXGroup", [field], AXRoleDescription="group",
                    AXTitle="Recipients")
    window, app = _window(group)
    app.attrs["AXFocusedUIElement"] = field
    scope = ax.scope_in(window, app, "focus")
    assert scope.label == "the group 'Recipients'"
    assert scope.holds(field)


def test_focus_in_another_window_narrows_nothing():
    other = Element("AXWindow")
    field = Element("AXTextField", AXParent=other)
    window, app = _window()
    app.attrs["AXFocusedUIElement"] = field
    assert ax.scope_in(window, app, "focus") is None


def test_an_unnamed_row_is_named_by_the_text_in_its_cells():
    cell = Element("AXCell", [Element("AXStaticText", AXValue="Wi-Fi")])
    row = Element("AXRow", [cell], AXRoleDescription="outline row")
    window, app = _window(row)
    assert _names(ax.read_window(window, app)) == [(1, "outline row", "Wi-Fi")]


@pytest.mark.parametrize("height", [0, 19])
def test_an_unnamed_row_is_never_numbered_whatever_its_size(height):
    # System Settings' sidebar spacers flip between these two heights.
    spacer = Element("AXRow", frame=(0, 0, 200, height),
                     AXRoleDescription="outline row")
    window, app = _window(spacer, Element("AXButton", AXTitle="OK",
                                          AXRoleDescription="button"))
    assert _names(ax.read_window(window, app)) == [(1, "button", "OK")]


def test_an_outline_row_is_open_or_closed_only_when_it_can_be():
    def row(*children, **attrs):
        return Element("AXRow", children, AXSubrole="AXOutlineRow",
                       AXTitle="Row", AXDisclosing=False, **attrs)
    window, app = _window(
        row(),
        row(Element("AXDisclosureTriangle", frame=None)),
        row(AXDisclosedRows=[object()]))
    assert [item.state for item in ax.read_window(window, app)] == [
        "", "closed", "open"]


def _menu_bar(open_menu=None):
    """A menu bar of File and Edit, each holding its whole menu as a closed
    menu bar menu does, `open_menu` the one whose item is selected."""
    items = []
    for title, entries in (("File", ("New", "Open")), ("Edit", ("Copy",))):
        menu = Element("AXMenu", [Element("AXMenuItem", AXTitle=entry,
                                          AXRoleDescription="menu item")
                                  for entry in entries])
        items.append(Element("AXMenuBarItem", [menu], AXTitle=title,
                             AXRoleDescription="menu bar item",
                             AXSelected=title == open_menu))
    return Element("AXMenuBar", items)


def test_the_menu_bar_comes_after_the_window_with_its_menus_closed():
    window, app = _window(_button("OK"))
    app.attrs["AXMenuBar"] = _menu_bar()
    assert _names(ax.read_window(window, app)) == [
        (1, "button", "OK"), (2, "menu bar item", "File"),
        (3, "menu bar item", "Edit")]


def test_an_open_menu_bar_menu_lists_its_items_last():
    window, app = _window(_button("OK"))
    app.attrs["AXMenuBar"] = _menu_bar(open_menu="File")
    found = ax.read_window(window, app)
    assert _names(found) == [
        (1, "button", "OK"), (2, "menu bar item", "File"),
        (3, "menu bar item", "Edit"), (4, "menu item", "New"),
        (5, "menu item", "Open")]
    assert [item.popup for item in found] == [False] * 3 + [True] * 2


def test_a_closed_submenu_and_separators_are_left_out():
    submenu = Element("AXMenu", [Element("AXMenuItem", AXTitle="TextEdit",
                                         AXRoleDescription="menu item")])
    menu = Element("AXMenu", [
        Element("AXMenuItem", [submenu], AXTitle="Open With",
                AXRoleDescription="menu item"),
        Element("AXMenuItem", AXRoleDescription="menu item"),
        Element("AXMenuItem", AXTitle="Close", AXRoleDescription="menu item")])
    window, app = _window(app_children=[menu])
    assert _names(ax.read_window(window, app)) == [
        (1, "menu item", "Open With"), (2, "menu item", "Close")]
    menu.attrs["AXChildren"][0].attrs["AXSelected"] = True
    assert [name for _i, _r, name in _names(ax.read_window(window, app))] == [
        "Open With", "TextEdit", "Close"]


def test_an_open_menu_makes_its_app_count_as_in_front():
    app = Element("AXApplication")
    app.attrs["AXMenuBar"] = _menu_bar()
    assert not ax.menu_open(app)
    app.attrs["AXMenuBar"] = _menu_bar(open_menu="Edit")
    assert ax.menu_open(app)


@pytest.mark.parametrize("char, mods, said", [
    ("R", 0, "Command+R"),
    ("\x08", 0, "Command+Delete"),
    ("\x08", 2, "Option+Command+Delete"),
    ("\uf706", 8, "F3"),
    ("\uf706", 9, "Shift+F3"),
    ("\uf70f", 8, "F12"),
])
def test_a_shortcut_names_keys_with_no_character(char, mods, said):
    item = Element("AXMenuItem", AXMenuItemCmdChar=char,
                   AXMenuItemCmdModifiers=mods)
    assert ax._shortcut(item) == said


# ---- a web page's controls --------------------------------------------------

def test_a_list_boxs_options_are_numbered_as_options(monkeypatch):
    """Safari gives a select element's and an ARIA listbox's options as text
    inside the list."""
    monkeypatch.setattr(ax, "_has_attribute", lambda e, a: False)
    apples = Element("AXStaticText", AXValue="Apples", AXSelected=True)
    pears = Element("AXStaticText", AXValue="Pears", AXSelected=False)
    window, app = _window(Element("AXList", (apples, pears), AXTitle="Fruit"),
                          Element("AXStaticText", AXValue="Just words"))
    found = ax.read_window(window, app)
    assert [(c.role, c.name, c.state) for c in found] == [
        ("option", "Apples", "selected"), ("option", "Pears", "not selected")]


def test_a_combo_boxs_open_list_numbers_its_items_as_options(monkeypatch):
    """AppKit gives an open combo box's items as selectable text fields."""
    monkeypatch.setattr(ax, "_has_attribute",
                        lambda e, a: a == "AXSelected" and "AXSelected" in e.attrs)
    red = Element("AXTextField", AXValue="Red", AXSelected=False)
    blue = Element("AXTextField", AXValue="Blue", AXSelected=False)
    window, app = _window(Element("AXList", (red, blue)))
    found = ax.read_window(window, app)
    assert [(c.role, c.name) for c in found] == [
        ("option", "Red"), ("option", "Blue")]


@pytest.mark.parametrize("listed, expanded, said", [
    (True, True, "expanded"), (True, False, "collapsed"), (False, False, "")])
def test_a_disclosure_button_says_whether_it_is_expanded(monkeypatch, listed,
                                                         expanded, said):
    """A web view answers AXExpanded for every element, but lists it only
    for those that have it."""
    monkeypatch.setattr(ax, "_has_attribute", lambda e, a: listed)
    button = Element("AXButton", AXTitle="Details", AXExpanded=expanded)
    assert ax._state_words(button, "AXButton") == said


def test_a_web_dialog_is_the_dialog():
    field = Element("AXTextField", AXTitle="New name")
    dialog = Element("AXGroup", (field,), AXSubrole="AXApplicationDialog")
    window, app = _window(Element("AXGroup", (dialog,)))
    scope = ax.scope_in(window, app, "dialog")
    assert scope is not None and field in scope.ids
    assert scope.label == "the dialog"


# ---- AppKit's controls ------------------------------------------------------

def test_a_row_is_named_by_its_text_field_cells_and_they_are_not_numbered(
        monkeypatch):
    """An AppKit list's or outline's items can be renamed, so each cell is a
    text field: the row is what is chosen."""
    monkeypatch.setattr(ax, "_has_attribute", lambda e, a: False)
    cell = Element("AXTextField", AXValue="Pears")
    row = Element("AXRow", (cell,), AXSubrole="AXTableRow", AXSelected=False)
    window, app = _window(Element("AXTable", (row,)))
    found = ax.read_window(window, app)
    assert [(c.control, c.name) for c in found] == [("AXRow", "Pears")]


def test_a_date_picker_is_one_control_showing_its_date(monkeypatch):
    from Foundation import NSDate

    monkeypatch.setattr(ax, "_has_attribute", lambda e, a: False)
    monkeypatch.setattr(ax, "_has_area", lambda e: True)
    arrow = Element("AXButton", AXSubrole="AXIncrementArrow")
    stepper = Element("AXIncrementor", (arrow,), AXValue=0.5)
    date = NSDate.dateWithTimeIntervalSince1970_(1789776000)  # 19th September 2026
    picker = Element("AXDateTimeArea", (stepper,), AXDescription="Delivery date",
                     AXValue=date)
    window, app = _window(picker)
    found = ax.read_window(window, app)
    assert [c.control for c in found] == ["AXDateTimeArea"]
    assert "September 2026" in found[0].state
