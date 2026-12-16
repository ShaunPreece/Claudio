"""macOS's window chrome (`ui.window_chrome`).

AppKit draws every control and the title bar in the app's appearance, which
`ui.dark_mode` sets, with no owner drawing, so wx is left to it. A modal
dialog runs its own loop and the window behind cannot become key, so there
is no activation to forward.
"""

import wx


def system_is_dark():
    """System Settings' Appearance. Read from the user's defaults rather than
    wx, whose answer follows the app's own appearance once `ui.dark_mode`
    has set it. With Auto, the key is there only while it is dark."""
    from Foundation import NSUserDefaults

    style = NSUserDefaults.standardUserDefaults().stringForKey_(
        "AppleInterfaceStyle")
    return style == "Dark"


def use_light_native_controls(app):
    pass


def name_app(app):
    """The app menu's Hide and Quit items carry the app's name, and wx's own
    guess at it is the script's, so a source run says "Quit main". The
    bundle's name is the one the Dock and Command+Tab use; a run with no
    bundle of its own is in Python's."""
    from Foundation import NSBundle

    name = NSBundle.mainBundle().objectForInfoDictionaryKey_("CFBundleName")
    name = str(name) if name else ""
    app.SetAppDisplayName(name if name and name.lower() != "python"
                          else "Claudio")


def apply_dark_titlebar(frame, dark):
    return True


def behind_a_modal(window):
    """wx's own modal dialogs only: a message box is an NSAlert, with no wx
    window to find."""
    return any(isinstance(child, wx.Dialog) and child.IsModal()
               for child in window.GetChildren())


def forward_to_modal(window):
    pass


def focus_opening_field(field):
    """A Mac dialog leaves VoiceOver on its first text, so letters typed at
    once go to Quick Nav rather than the field."""
    field.SetFocus()


def start_chosen(dialog):
    """Whether the window has a first responder to open on. A Mac dialog
    with none opens with the keyboard on the window, and VoiceOver starts
    on its first text rather than a control."""
    import objc

    window = objc.objc_object(c_void_p=dialog.GetHandle()).window()
    return window is None or window.initialFirstResponder() is not None


def start_on(control):
    """The window's initial first responder, so it becomes key with focus
    already on `control`. Left to wx, focus is put there just after the
    window arrives, and VoiceOver reads the window, then the control, then
    the window's text again around it."""
    import objc

    view = objc.objc_object(c_void_p=control.GetHandle())
    # A list's or a multi-line box's handle is the scroll view around it,
    # which cannot take the keyboard; the control is its document view.
    if view.respondsToSelector_("documentView") and view.documentView():
        view = view.documentView()
    view.window().setInitialFirstResponder_(view)


def show_dialog(dialog):
    """On screen first, then key. wx's Show makes the window key and then
    orders it in, so VoiceOver hears focus reach the window and its
    control before the window is created, and that late creation makes it
    read the window's text a second time."""
    import objc

    objc.objc_object(c_void_p=dialog.GetHandle()).window().orderFront_(None)
    dialog.Show()
