"""Every control in App settings that takes focus has a name a screen reader
announces, read through UI Automation rather than wx's own GetName.

Built hidden: nothing is shown and focus does not move.
"""

import pytest


wx = pytest.importorskip("wx")

import features  # noqa: E402
from helpers import controls, heard_name  # noqa: E402


def test_every_control_that_takes_focus_is_named(build_settings):
    dialog = build_settings()
    # A spin control's handle is its arrows, which are no tab stop; the field
    # typed into is a separate window, named by the label before it. The
    # notebook is left unnamed: focus lands on a tab, which is named, and a
    # name on the tab control adds words without saying which page is open.
    # A scrolled page's scroll bars, windows of their own on a Mac, take no
    # keyboard focus there.
    unnamed = [type(c).__name__ for c in controls(dialog)
               if c.AcceptsFocus()
               and not isinstance(c, (wx.Panel, wx.SpinCtrl, wx.Notebook,
                                      wx.ScrollBar))
               and not heard_name(c)]
    assert unnamed == []


@pytest.mark.skipif(not features.ABOUT_BOXES,
                    reason="the explanations are static text here")
def test_each_explanation_is_named_after_its_label(build_settings):
    dialog = build_settings()
    named = {heard_name(c) for c in controls(dialog)
             if isinstance(c, wx.TextCtrl) and c.IsMultiLine()}
    assert {"About the listen lock:", "About the Voice Assistant:",
            "About speaking into a window:", "About the Project Launcher:",
            "About these settings:", "Update status:"} <= named


@pytest.mark.skipif(features.ABOUT_BOXES,
                    reason="the explanations are text boxes here")
def test_no_explanation_is_a_tab_stop(build_settings):
    dialog = build_settings()
    assert [c for c in controls(dialog)
            if isinstance(c, wx.TextCtrl) and c.IsMultiLine()] == []


def _mnemonics(windows):
    """The access letter of each labelled control in `windows`, lower case.
    A doubled ampersand is a literal one, not a mnemonic."""
    letters = []
    for window in windows:
        if isinstance(window, (wx.StaticText, wx.CheckBox, wx.Button,
                               wx.RadioButton, wx.StaticBox)):
            label = window.GetLabel().replace("&&", "")
            if "&" in label:
                letters.append(label[label.index("&") + 1].lower())
    return letters


def test_no_access_letter_is_used_twice_on_a_tab(build_settings):
    # Two controls sharing a letter make Alt and that letter move focus
    # between them instead of pressing either, so a checkbox sharing the Save
    # button's S stops Alt+S saving on its tab.
    dialog = build_settings()
    buttons = [c for c in dialog._panel.GetChildren()
               if isinstance(c, wx.Button)]
    clashes = {}
    for index in range(dialog.notebook.GetPageCount()):
        letters = _mnemonics([*controls(dialog.notebook.GetPage(index)),
                              *buttons])
        repeated = sorted({one for one in letters if letters.count(one) > 1})
        if repeated:
            clashes[dialog.notebook.GetPageText(index)] = repeated
    assert clashes == {}
