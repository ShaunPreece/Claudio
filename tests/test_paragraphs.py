"""Paragraphs a dialog reads out as it opens. Built hidden."""

import pytest


wx = pytest.importorskip("wx")

pytestmark = pytest.mark.usefixtures("no_focus")

from ui.paragraphs import add_paragraphs, set_wrapped  # noqa: E402


def test_one_static_per_paragraph_straight_on_the_dialog(app):
    dlg = wx.Dialog(None)
    try:
        sizer = wx.BoxSizer(wx.VERTICAL)
        add_paragraphs(dlg, sizer, "One.\n\nTwo.", wrap_dip=400, border=8)
        statics = [w for w in dlg.GetChildren()
                   if isinstance(w, wx.StaticText)]
        assert [s.GetLabel() for s in statics] == ["One.", "Two."]
    finally:
        dlg.Destroy()


def test_a_panel_is_refused(app):
    """JAWS reads none of a dialog's text on open when it sits in a panel,
    and NVDA does, so the fault would pass unnoticed."""
    dlg = wx.Dialog(None)
    try:
        panel = wx.Panel(dlg)
        with pytest.raises(TypeError):
            add_paragraphs(panel, wx.BoxSizer(wx.VERTICAL), "One.",
                           wrap_dip=400, border=8)
    finally:
        dlg.Destroy()


def test_a_changed_label_is_wrapped_again_at_the_same_width(app):
    """wx skips a Wrap at the width it last wrapped at, so a long label set
    after a short one would stay on one line."""
    dlg = wx.Dialog(None)
    try:
        static = wx.StaticText(dlg, label="Short.")
        static.Wrap(300)
        set_wrapped(static, "word " * 100, 300)
        assert "\n" in static.GetLabel()
    finally:
        dlg.Destroy()
