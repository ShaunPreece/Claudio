"""Whether a control is hidden: something else answers a hit test at its
point, and an open dialog settles an answer that merely contains it."""

import pytest

from win.selfdrive import uia


class Node:
    """An element in a fake tree, for hit testing."""

    def __init__(self, identity, parent=None):
        self.identity = identity
        self.parent = parent

    def runtime_id(self):
        return self.identity

    def control_type(self):
        return 50033

    def name(self):
        return ""

    def release(self):
        pass


class Walker:
    def parent(self, node):
        return node.parent


@pytest.mark.parametrize("on_top, expected", [
    ("label", True),     # the text inside the button: still the button
    ("button", True),
    ("dialog", False),   # a dialog over it
    # What contains it: Notepad's window, at its System menu.
    ("window", True),
])
def test_a_control_is_hidden_only_when_something_else_is_on_top(
        monkeypatch, on_top, expected):
    window = Node((1,))
    button = Node((2,), window)
    label = Node((3,), button)
    dialog = Node((4,), window)
    nodes = {"label": label, "button": button, "dialog": dialog,
             "window": window}

    class Automation:
        def element_from_point(self, _x, _y):
            return nodes[on_top]

        def raw_walker(self):
            return Walker()

    monkeypatch.setattr(uia, "automation", Automation)
    assert uia._on_top(button, (5, 5)) is expected


class Dialogs:
    def __init__(self, topmost):
        self._topmost = topmost

    def topmost(self):
        return self._topmost


@pytest.mark.parametrize("dialog, control, expected", [
    # Notepad's title bar: the window answers, and no dialog is open.
    (None, "toolbar", True),
    # Hydra's Settings backdrop: the pane holding the window answers, and
    # the toolbar is outside the open dialog.
    ("dialog", "toolbar", False),
    # The same backdrop answers for the dialog's own Close button.
    ("dialog", "close", True),
])
def test_an_answer_that_contains_the_control_is_settled_by_an_open_dialog(
        monkeypatch, dialog, control, expected):
    root = Node((1,))
    toolbar = Node((2,), root)
    box = Node((3,), root)
    close = Node((4,), box)
    controls = {"toolbar": toolbar, "close": close}

    class Automation:
        def element_from_point(self, _x, _y):
            return root

        def raw_walker(self):
            return Walker()

    monkeypatch.setattr(uia, "automation", Automation)
    topmost = box.identity if dialog else None
    assert uia._on_top(controls[control], (5, 5), Dialogs(topmost)) is expected
