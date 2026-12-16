"""macOS's control names (`ui.control_names`): the label's text set as the
AppKit control's accessibility label, which VoiceOver reads.

Windows' rule is kept exactly: the static text IMMEDIATELY before a field, in
creation order among the same parent's children, names it, and anything
between them breaks the link. Buttons, checkboxes and radio buttons carry
their own titles and are left alone.

wx's spin control on a Mac is a composite: a text box and arrow buttons, each
a window of its own and each a stop for VoiceOver, so the name reaches them.
"""

import objc
import wx


# The controls with no title of their own.
_FIELDS = (wx.TextCtrl, wx.ListBox, wx.Choice, wx.ComboBox, wx.SpinCtrl,
           wx.Slider, wx.Gauge, wx.ListCtrl, wx.TreeCtrl)


def _view(window):
    """The AppKit view VoiceOver lands on: for a multiline text box, the text
    view inside wx's scroll view."""
    view = objc.objc_object(c_void_p=window.GetHandle())
    if view.respondsToSelector_("documentView") and view.documentView():
        return view.documentView()
    return view


def _name(window, label):
    view = _view(window)
    if not view.accessibilityLabel():
        view.setAccessibilityLabel_(label)


def name_from_labels(top):
    pending = [top]
    while pending:
        parent = pending.pop()
        label = None
        for child in parent.GetChildren():
            if isinstance(child, wx.StaticText):
                label = child.GetLabelText()
                continue
            if label and isinstance(child, _FIELDS):
                _name(child, label)
                if isinstance(child, wx.SpinCtrl):
                    for part in child.GetChildren():
                        _name(part, label)
            label = None
            if child.GetChildren():
                pending.append(child)
