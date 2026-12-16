"""A Mac dialog that chooses no control to open on opens on the first in tab
order, as a Windows dialog does by itself (`window_chrome.first_control`)."""

import pytest


wx = pytest.importorskip("wx")

from ui import window_chrome  # noqa: E402


@pytest.fixture
def dialog(app):
    built = wx.Dialog(None)
    yield built
    built.Destroy()


def test_text_is_passed_over_for_the_first_control(dialog):
    wx.StaticText(dialog, label="Search:")
    field = wx.TextCtrl(dialog)
    wx.Button(dialog, label="Close")
    assert window_chrome.first_control(dialog) is field


def test_a_control_inside_a_panel_is_found(dialog):
    panel = wx.Panel(dialog)
    items = wx.ListBox(panel, choices=["one"])
    assert window_chrome.first_control(dialog) is items


def test_a_notebook_opens_on_its_page_not_its_tabs(dialog):
    book = wx.Notebook(dialog)
    page = wx.Panel(book)
    check = wx.CheckBox(page, label="Speak each reply")
    book.AddPage(page, "General")
    assert window_chrome.first_control(dialog) is check


def test_a_disabled_control_is_passed_over(dialog):
    first = wx.Button(dialog, label="Remove")
    first.Disable()
    second = wx.Button(dialog, label="Close")
    assert window_chrome.first_control(dialog) is second
