"""The shared tabbed page control, and the Mac's keys for changing tab."""

import ast
import sys

import pytest
import wx

from helpers import project_sources


def test_every_notebook_is_the_shared_one():
    """A plain wx.Notebook has no key for changing tab on a Mac."""
    plain = []
    for source in project_sources():
        for node in ast.walk(source.tree):
            if isinstance(node, ast.Call) and ast.unparse(node.func) == "wx.Notebook":
                plain.append(f"{source.path.name}:{node.lineno}")
    assert plain == []


class _Key:
    """The parts of a wx.KeyEvent the hook reads. Command is what wx calls
    Control on a Mac; `control` is the Control key itself."""

    def __init__(self, key, command=False, control=False, shift=False, alt=False):
        self.key, self.command, self.control = key, command, control
        self.shift, self.alt = shift, alt
        self.skipped = False

    def GetKeyCode(self):
        return self.key

    def CmdDown(self):
        return self.command

    def RawControlDown(self):
        return self.control

    def ShiftDown(self):
        return self.shift

    def AltDown(self):
        return self.alt

    def Skip(self):
        self.skipped = True


@pytest.fixture
def notebook(app):
    if sys.platform != "darwin":
        pytest.skip("the Mac's tab keys")
    from mac.notebooks import Notebook
    dialog = wx.Dialog(None)
    book = Notebook(dialog)
    for name in ("One", "Two", "Three"):
        book.AddPage(wx.Panel(book), name)
    yield book
    dialog.Destroy()


@pytest.mark.parametrize("key, expected", [
    (_Key(ord("]"), command=True, shift=True), 1),
    (_Key(ord("}"), command=True, shift=True), 1),
    (_Key(ord("["), command=True, shift=True), 2),
    (_Key(ord("]"), command=True), 1),
    (_Key(ord("["), command=True), 2),
])
def test_a_tab_key_changes_tab(notebook, key, expected):
    notebook._on_char_hook(key)
    assert notebook.GetSelection() == expected
    assert not key.skipped


@pytest.mark.parametrize("key", [
    _Key(wx.WXK_TAB),
    _Key(wx.WXK_TAB, command=True),
    _Key(ord("]"), control=True, shift=True),
    _Key(ord("]"), command=True, alt=True),
    _Key(wx.WXK_TAB, control=True),
])
def test_any_other_key_passes_on(notebook, key):
    notebook._on_char_hook(key)
    assert notebook.GetSelection() == 0
    assert key.skipped
