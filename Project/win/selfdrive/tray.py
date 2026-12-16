"""Apps that live in the notification area, reached without bringing it forward.

A TRAY-ONLY APP HAS NO WINDOW TO CHOOSE. Choosing the tray overflow as the
target instead brings it to the front, which takes the user's focus and is not
what they asked for. Every icon is a button in the taskbar's UIA tree, and the
closed overflow window still exposes all of its icons, each reporting
offscreen.

WHAT A PRESS DELIVERS: Invoke, the MSAA
default action, Enter on the focused icon, and even a real mouse click in the
open overflow each send the app WM_LBUTTONDOWN and WM_LBUTTONUP, and never
NIN_SELECT. An app that waits for NIN_SELECT alone ignores all of them, so
opening the overflow first buys nothing. The default action is the one used:
Invoke also moves the foreground to the invisible overflow window and leaves
the user's focus there.

THE CONTEXT MENU IS THE SECOND WAY IN. ShowContextMenu on the hidden icon
sends the app WM_RBUTTONDOWN and WM_RBUTTONUP, which is what puts up its own
tray menu, and most have an Open or Show item.

Windows 11 only. Its taskbar is XAML; the Windows 10 tray is a toolbar this
does not read, and there `icons` finds nothing and apps are launched instead."""

import time

from applog import log

from . import uia, windows


# The taskbar, holding the icons the user chose to keep visible, and the
# overflow behind "Show Hidden Icons", holding the rest.
_HOSTS = ("Shell_TrayWnd", "TopLevelWindowForOverflowXamlIsland")
# The XAML island inside each. Its sibling InputSite window exposes the same
# tree again, so only this one is read.
_ISLAND = "Windows.UI.Composition.DesktopWindowContentBridge"
# What an app's icon is called, as opposed to the clock, volume, network and
# the other system buttons, which are "SystemTrayIcon".
_APP_ICON = "NotifyItemIcon"


def _label(name):
    """An icon's name is its tooltip, often with a status after a line break
    ("Dropbox 275.4\\nUp to date") and a leading space. The first line is the
    app."""
    lines = (name or "").strip().splitlines()
    return " ".join(lines[0].split()) if lines else ""


def _islands():
    import win32gui

    found = []
    for host_class in _HOSTS:
        host = win32gui.FindWindow(host_class, None)
        if host:
            island = win32gui.FindWindowEx(host, 0, _ISLAND, None)
            if island:
                found.append(island)
    return found


def _walk(work):
    """Call `work(element, label)` on every app icon until it returns
    something other than None, and return that."""
    automation = uia.automation()
    for island in _islands():
        tree = automation.element_from_handle(island)
        array = tree.find_all(automation.true_condition())
        try:
            for position in range(len(array)):
                element = array[position]
                try:
                    if element.automation_id() != _APP_ICON:
                        continue
                    answer = work(element, _label(element.name()))
                    if answer is not None:
                        return answer
                finally:
                    element.release()
        finally:
            array.release()
            tree.release()
    return None


def icons():
    """The labels of every app icon in the tray, visible or hidden, in tray
    order. [] when the tray cannot be read."""
    labels = []
    try:
        _walk(lambda _element, label: labels.append(label) if label else None)
    except (uia.UiaError, OSError) as exc:
        log(f"tray: could not read the icons: {exc}")
    return labels


def press(label):
    """Press the icon with this label: a plain left click to its app (see the
    module docstring). Raises UiaError if it is no longer there or will not
    be pressed."""
    pressed = _walk(lambda element, found:
                    element.do_default_action() if found == label else None)
    if pressed is None:
        raise uia.UiaError(f"The tray icon {label} is not there any more.")
    if not pressed:
        raise uia.UiaError(f"The tray icon {label} would not be pressed.")


def ask_for_menu(label):
    """Ask the icon with this label for its context menu: a right click to its
    app, with the overflow left closed and nothing focused. Raises UiaError
    if the icon is gone or will not be asked."""
    asked = _walk(lambda element, found:
                  element.show_context_menu() if found == label else None)
    if asked is None:
        raise uia.UiaError(f"The tray icon {label} is not there any more.")
    if not asked:
        raise uia.UiaError(f"The tray icon {label} will not open its menu.")


_MENU_ITEM = 50011


def wait_for_menu(shell, timeout=3.0, poll=0.1):
    """The popup menu an app just put up, or None. The shell's own menus are
    never it."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        found = windows.popup_menus(lambda pid: pid != shell)
        if found:
            # The topmost, as EnumWindows met it first.
            return found[-1]
        time.sleep(poll)
    return None


def menu_items(menu):
    """The names of the enabled items in a popup menu, in order."""
    automation = uia.automation()
    tree = automation.element_from_handle(menu)
    array = tree.find_all(automation.true_condition())
    names = []
    try:
        for position in range(len(array)):
            element = array[position]
            try:
                if element.control_type() == _MENU_ITEM and element.enabled():
                    names.append(element.name())
            finally:
                element.release()
    finally:
        array.release()
        tree.release()
    return [name for name in names if name]


def choose(menu, name):
    """Choose a menu item by its name. Raises UiaError if it is gone or will
    not be chosen."""
    automation = uia.automation()
    tree = automation.element_from_handle(menu)
    array = tree.find_all(automation.true_condition())
    try:
        for position in range(len(array)):
            element = array[position]
            try:
                if (element.control_type() == _MENU_ITEM
                        and element.name() == name):
                    if element.invoke():
                        return
                    raise uia.UiaError(f"The menu item {name} would not be chosen.")
            finally:
                element.release()
    finally:
        array.release()
        tree.release()
    raise uia.UiaError(f"The menu item {name} is not there any more.")


def shell_pid():
    """The process that draws the taskbar. Its own windows, such as the
    tooltip a press can raise, are never the window an app opened."""
    import win32gui
    import win32process

    taskbar = win32gui.FindWindow(_HOSTS[0], None)
    return win32process.GetWindowThreadProcessId(taskbar)[1] if taskbar else None
