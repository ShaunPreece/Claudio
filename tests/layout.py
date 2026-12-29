"""What a sighted user would see wrong in a window, found by measuring it:
text cut off, controls off the edge or on top of each other, a control
jammed against a dialog's edge, a window bigger than the screen.

The windows are built and never shown. Sizers lay out a hidden window exactly
as they lay out a shown one, so nothing here takes focus or needs a person.
`DevTools/layout_check.py` runs the same checks at more than one scaling and
photographs each window for the look a measurement cannot give.
"""

import wx
from wx.lib.scrolledpanel import ScrolledPanel

from ui import window_chrome


# Controls whose best size is the room their text needs, so a control smaller
# than its best size shows its text cut. For edit boxes, lists and panels the
# best size is only a default and says nothing about clipping.
_SIZED_BY_TEXT = (wx.StaticText, wx.Button, wx.CheckBox, wx.RadioButton,
                  wx.Choice, wx.ComboBox, wx.SpinCtrl)

# Containers: laid out edge to edge by design, so they are exempt from the
# edge rule, and their children are what gets checked.
_CONTAINERS = (wx.Panel, wx.BookCtrlBase, wx.StatusBar, wx.StaticBox)

# A read-only explanation box this short is meant to show all its text; a
# taller one (a diff, a release note) scrolls by design.
_SHORT_BOX_LINES = 6


def lay_out(window):
    """Size and lay out the unshown `window` as showing it would."""
    if isinstance(window, wx.Dialog):
        window.prepare()
    window.Layout()


def problems(window):
    """Every layout problem in the top-level `window`, as sentences naming
    the window and the control."""
    found = []
    title = window.GetTitle() or type(window).__name__
    client = window.GetClientRect()
    area = window_chrome.work_area(window)
    width, height = window.GetSize()
    if width > area.width or height > area.height:
        found.append(f"{title}: the window is {width} by {height}, bigger "
                     f"than the screen's {area.width} by {area.height}")
    for child in _shown_children(window):
        _check(window, child, client, found, title)
    status = window.GetStatusBar() if isinstance(window, wx.Frame) else None
    if status:
        _check_status_bar(status, found, title)
    return found


def _check(top, window, top_client, found, title):
    name = f"{title}: {describe(window)}"
    rect = window.GetRect()
    parent = window.GetParent()
    if isinstance(parent, (ScrolledPanel, wx.ScrolledWindow)):
        room = wx.Rect(wx.Point(0, 0), parent.GetVirtualSize())
    elif isinstance(parent, wx.Notebook):
        # A page's position is in the notebook's own coordinates on Windows
        # and in its client area's on a Mac, so only its size is compared.
        room = wx.Rect(rect.GetPosition(), parent.GetClientSize())
    else:
        room = parent.GetClientRect()
    if not _contains(room, rect):
        found.append(f"{name} runs off its container: {_rect(rect)} in "
                     f"{_rect(room)}")
    if isinstance(window, _SIZED_BY_TEXT) and window.GetLabel():
        best = window.GetBestSize()
        if rect.width < best.width or rect.height < best.height:
            found.append(f"{name} is {rect.width} by {rect.height}, too small "
                         f"for its text, which needs {best.width} by "
                         f"{best.height}")
    if isinstance(window, wx.TextCtrl) and window.IsMultiLine():
        _check_box_lines(window, name, found)
    # Dialogs only: a main window's conversation runs edge to edge by design.
    if isinstance(top, wx.Dialog) and not isinstance(window, _CONTAINERS):
        screen = window.GetScreenRect()
        on_top = wx.Rect(top.ScreenToClient(screen.GetPosition()),
                         screen.GetSize())
        if _touches_edge(on_top, top_client, top.FromDIP(2)):
            found.append(f"{name} touches the edge of the window")
    if not isinstance(window, wx.BookCtrlBase):
        _check_overlaps(window, name, found)
    for child in _shown_children(window):
        _check(top, child, top_client, found, title)


def _check_overlaps(window, name, found):
    """Children of `window` on top of one another. A static box is drawn
    round the controls it groups, and a book's pages share one place."""
    children = [child for child in _shown_children(window)
                if not isinstance(child, wx.StaticBox)]
    for index, first in enumerate(children):
        for second in children[index + 1:]:
            overlap = first.GetRect().Intersect(second.GetRect())
            if overlap.width > 1 and overlap.height > 1:
                found.append(f"{name}: {describe(first)} overlaps "
                             f"{describe(second)}")


def _check_box_lines(box, name, found):
    """A short box whose text does not fit: its last line is cut or hidden,
    and nothing on screen says there is more."""
    line = box.GetCharHeight()
    if not line:
        return
    visible = box.GetClientSize().height / line
    lines = box.GetNumberOfLines()
    if box.GetValue() and visible < _SHORT_BOX_LINES and lines > visible:
        found.append(f"{name} shows {visible:.1f} of its {lines} lines")


def _check_status_bar(status, found, title):
    dc = wx.ClientDC(status)
    dc.SetFont(status.GetFont())
    margin = status.FromDIP(8)
    for field in range(status.GetFieldsCount()):
        text = status.GetStatusText(field)
        if not text:
            continue
        needed = dc.GetTextExtent(text).width + margin
        width = status.GetFieldRect(field).width
        if width < needed:
            found.append(f"{title}: status bar field {field + 1} is {width} "
                         f"wide, too narrow for '{text}', which needs {needed}")


def describe(window):
    """The control as a sighted reader would point at it: its kind and its
    label, or the start of its text."""
    kind = type(window).__name__
    label = window.GetLabel() if not isinstance(window, wx.TextCtrl) else ""
    if not label and isinstance(window, wx.TextCtrl):
        label = window.GetValue()
    label = " ".join(label.replace("&", "").split())
    if len(label) > 40:
        label = label[:37] + "..."
    return f"{kind} '{label}'" if label else kind


def _shown_children(window):
    """The children a sighted user sees. An empty label is left out: the app
    keeps a few at one pixel to carry what a screen reader announces."""
    return [child for child in window.GetChildren()
            if child.IsShown() and not child.IsTopLevel()
            and not isinstance(child, wx.StatusBar)
            and not (isinstance(child, wx.StaticText) and not child.GetLabel())]


def _contains(outer, inner):
    return (inner.x >= outer.x and inner.y >= outer.y
            and inner.x + inner.width <= outer.x + outer.width
            and inner.y + inner.height <= outer.y + outer.height)


def _touches_edge(rect, client, gap):
    return (rect.x < gap or rect.y < gap
            or client.width - (rect.x + rect.width) < gap
            or client.height - (rect.y + rect.height) < gap)


def _rect(rect):
    return f"({rect.x}, {rect.y}, {rect.width} by {rect.height})"
