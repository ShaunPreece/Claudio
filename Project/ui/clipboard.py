"""Putting text on the system clipboard."""

import wx


def copy_to_clipboard(text):
    """Put `text` on the clipboard. False when the clipboard could not be
    opened, which happens while another app holds it.

    Flushed, so the text survives Claudio closing: without it the clipboard
    empties when the app exits, which is likely straight after an update or a
    sign-in link is copied."""
    if not wx.TheClipboard.Open():
        return False
    try:
        wx.TheClipboard.SetData(wx.TextDataObject(text))
        wx.TheClipboard.Flush()
    finally:
        wx.TheClipboard.Close()
    return True
