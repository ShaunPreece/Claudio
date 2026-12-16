"""Photographing a wx window for the DevTools checks that run on a hidden
desktop (`layout_check.py`, `dark_controls_check.py`)."""

import ctypes

import wx


PW_RENDERFULLCONTENT = 2


def photograph(window, path):
    """Save the window as drawn to the PNG at `path`, through PrintWindow,
    which works on a desktop nobody is looking at. False when PrintWindow
    failed, which leaves a blank picture."""
    width, height = window.GetSize()
    bitmap = wx.Bitmap(width, height)
    dc = wx.MemoryDC(bitmap)
    drawn = ctypes.windll.user32.PrintWindow(
        ctypes.c_void_p(window.GetHandle()), ctypes.c_void_p(dc.GetHandle()),
        PW_RENDERFULLCONTENT)
    dc.SelectObject(wx.NullBitmap)
    bitmap.SaveFile(path, wx.BITMAP_TYPE_PNG)
    return bool(drawn)
