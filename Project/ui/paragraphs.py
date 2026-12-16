"""Text laid out as one static text per paragraph."""

import wx


def add_paragraphs(dialog, sizer, text, wrap_dip, border):
    """Add `text` to `sizer`, one static text per paragraph, each wrapped at
    `wrap_dip` and bordered left, right and above by `border` pixels.

    ONE CONTROL PER PARAGRAPH, so the breaks survive as breaks a screen
    reader can hear.

    THE PARAGRAPHS ARE CHILDREN OF THE DIALOG ITSELF, never of a wx.Panel in
    it. JAWS reads a dialog's static text as it opens only when the statics
    are direct children: inside a panel it reads the focused button and
    nothing else. NVDA reads either. Refused rather than allowed, because the
    fault is silent in NVDA, the reader a change is usually checked with.
    """
    if not isinstance(dialog, wx.TopLevelWindow):
        raise TypeError("add_paragraphs needs the dialog itself, not a panel")
    for para in text.split("\n\n"):
        item = wx.StaticText(dialog, label=para)
        item.Wrap(dialog.FromDIP(wrap_dip))
        sizer.Add(item, 0, wx.LEFT | wx.RIGHT | wx.TOP, border)


def set_wrapped(static, label, width):
    """Give `static` a new label, wrapped at `width` pixels.

    wx 3.3.3 skips a Wrap at the width it last wrapped at, even after the
    label has changed, so a new label set with SetLabel and Wrap stays on one
    line as wide as it is long. Wrapping to -1 first clears that."""
    static.SetLabel(label)
    static.Wrap(-1)
    static.Wrap(width)
