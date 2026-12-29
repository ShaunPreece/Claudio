"""The main window's title, theme colours and remembered size: everything about
the frame that is not the conversation.

The platform supplies:
  - `use_light_native_controls(app)`: set wx's own appearance before the
    first window is created, for the theme `ui.dark_mode` gives controls.
  - `name_app(app)`: give wx the app's name, for the system's own items
    that carry it, before the first window is created.
  - `apply_dark_titlebar(frame, dark)`: the caption bar in the theme. True
    if it took; cosmetic, so it never raises.
  - `behind_a_modal(window)`: whether one of this window's own dialogs,
    a message box included, is open over it.
  - `forward_to_modal(window)`: pass the activation of a window behind its
    own dialog on to the dialog.
  - `focus_opening_field(field)`: give a dialog's field the keyboard once
    the dialog is up, where the system does not.
  - `start_on(control)`: before its dialog is shown, make `control` the one
    the dialog opens with the keyboard on.
  - `start_chosen(dialog)`: whether the dialog opens with the keyboard on a
    control, chosen in code or by the system, so `open_on_first_control`
    leaves it alone.
  - `show_dialog(dialog)`: show a modeless dialog so a screen reader reads
    it once as it arrives.
  - `system_is_dark()`: whether the system's own setting asks apps to be
    dark, whatever appearance this app has given wx.
"""

import os
import sys

import wx

import settings
import spoken
from applog import log


if sys.platform == "win32":
    from win.window_chrome import (
        apply_dark_titlebar,
        behind_a_modal,
        focus_opening_field,
        forward_to_modal,
        name_app,
        show_dialog,
        start_chosen,
        start_on,
        system_is_dark,
        use_light_native_controls,
    )
elif sys.platform == "darwin":
    from mac.window_chrome import (
        apply_dark_titlebar,
        behind_a_modal,
        focus_opening_field,
        forward_to_modal,
        name_app,
        show_dialog,
        start_chosen,
        start_on,
        system_is_dark,
        use_light_native_controls,
    )
else:
    raise ImportError(f"No window chrome for {sys.platform}: the Windows one "
                      "is win/window_chrome.py")


def open_on_first_control(dialog):
    """Before `dialog` is shown, where nothing has chosen the control it opens
    on, choose the first in tab order, as Windows does by itself. A
    notebook's tabs are passed over for the first control of the page shown,
    which is where Windows lands too."""
    if start_chosen(dialog):
        return
    control = first_control(dialog)
    if control is not None:
        start_on(control)


def first_control(window):
    """The first control in `window`, in tab order, that takes the keyboard,
    or None."""
    for child in window.GetChildren():
        if (not child.IsShown() or not child.IsEnabled()
                or isinstance(child, wx.TopLevelWindow)):
            continue
        if isinstance(child, wx.BookCtrlBase):
            page = child.GetCurrentPage()
            found = first_control(page) if page is not None else None
        elif (isinstance(child, wx.Control)
              and child.AcceptsFocusFromKeyboard()):
            found = child
        else:
            # A container: a Mac panel says it accepts focus itself, so what
            # it holds is looked in rather than its own answer trusted. A
            # static box holds its checkboxes the same way.
            found = first_control(child)
        if found is not None:
            return found
    return None


def title_prefix():
    """"Claudio", or "Claudio (LABEL)" when CLAUDE_TERM_LABEL is set, so a dev
    copy running beside the installed one is told apart by a screen reader."""
    label = (os.environ.get("CLAUDE_TERM_LABEL") or "").strip()
    return f"Claudio ({label})" if label else "Claudio"


_ORDINALS = ("second", "third", "fourth", "fifth", "sixth", "seventh",
             "eighth", "ninth", "tenth")


def ordinal(number):
    """"second" for 2, up to "tenth"; "11th", "22nd" beyond."""
    if 2 <= number <= 10:
        return _ORDINALS[number - 2]
    return spoken.ordinal(number)


def parent_name(path):
    """The name of the folder `path` is in: "Old" for D:\\Old\\App, the drive
    for D:\\App."""
    parent = os.path.dirname(os.path.normpath(os.path.abspath(path)))
    return os.path.basename(parent) or parent.rstrip("\\/")


def window_title(folder, number=1, parent=None, launcher=False,
                 assistant=False, remote=False, path=None):
    """The main window's title, with what tells one Claudio window from
    another first and the app's name after it: Alt+Tab reads a title from the
    start, and the next press cuts it off.

    `parent`: the folder's parent, given when another folder of the same name
    is open, since that is a different project. `number`: 2 or more for a
    further window on the same folder, which is the same project, so it is
    called a window rather than numbered like a second project.

    "Remote Control on" comes straight after the folder, so it is heard on
    every Alt+Tab: anyone with the phone or claude.ai can send prompts to
    that window. The launcher is always on and says so in its name."""
    if launcher:
        parts = ["Project Launcher", folder, title_prefix()]
    elif assistant:
        # Always the same folder, so its name would only repeat itself.
        parts = ["Assistant", title_prefix()]
    else:
        # Commas, not brackets, within the name: screen readers differ on
        # whether they speak a bracket, and every one pauses at a comma.
        name = folder
        if parent:
            name += f", in {parent}"
        if number > 1:
            name += f", {ordinal(number)} window"
        parts = [name]
        if remote:
            parts.append("Remote Control on")
        parts.append(f"{title_prefix()} Project")
    if path:
        parts.append(path)
    return ". ".join(parts)


# ---- theme ---------------------------------------------------------------

# Also the conversation's background (transcript_base.PALETTES).
PANEL_BG = {"light": (255, 255, 255), "dark": (0x15, 0x18, 0x1D)}
THEME_CHOICES = ("system", "light", "dark")


def resolve_theme(choice):
    """The stored choice as "light" or "dark". "system" follows the system's
    app colour mode; an unknown value is treated as "system"."""
    if choice in ("light", "dark"):
        return choice
    return "dark" if system_is_dark() else "light"


# ---- size ----------------------------------------------------------------

# Sizes are in DIPs, not pixels. The process is per-monitor DPI aware (see
# main.py), so a DIP size looks the same on every monitor and a pixel size
# does not.
DEFAULT_FRAME_SIZE_DIP = (900, 700)
# The smallest saved size honoured, so a stray value cannot leave the window
# too small to use.
MIN_FRAME_SIZE_DIP = (700, 500)


def work_area(window):
    """The part of the screen `window` is on that a window can use, in screen
    coordinates: all of it but the taskbar, or the Mac's menu bar and Dock."""
    # -1, for a window on no screen, becomes the main one.
    return wx.Display(max(wx.Display.GetFromWindow(window), 0)).GetClientArea()


def fit_on_screen(window):
    """Bring `window` inside its screen's work area, smaller if it has to be.
    A DIP size grows with the display's scaling and the screen does not: 600
    DIPs at 175% is taller than a 1080 pixel screen."""
    area = work_area(window)
    rect = window.GetRect()
    width = min(rect.width, area.width)
    height = min(rect.height, area.height)
    fitted = wx.Rect(min(max(rect.x, area.x), area.x + area.width - width),
                     min(max(rect.y, area.y), area.y + area.height - height),
                     width, height)
    if fitted != rect:
        # SetInitialSize makes the size it is given the minimum too, and a
        # window cannot be set smaller than its minimum.
        least = window.GetMinSize()
        window.SetMinSize(wx.Size(min(least.width, width),
                                  min(least.height, height)))
        window.SetSize(fitted)


def saved_frame_size_dip():
    """The restore-down size to open with: the saved one if sane, else the
    default."""
    size = settings.WINDOW_SIZE.get()
    if not (size and len(size) == 2):
        return DEFAULT_FRAME_SIZE_DIP
    try:
        w, h = int(size[0]), int(size[1])
    except (TypeError, ValueError):
        return DEFAULT_FRAME_SIZE_DIP
    return (max(MIN_FRAME_SIZE_DIP[0], w), max(MIN_FRAME_SIZE_DIP[1], h))


def restore_frame_size(frame):
    """Size the frame to the saved restore-down size, then maximise if it was
    left maximised (the default on first run). Setting the size first is what
    makes restore-down return to the user's own size. Needs the frame to exist,
    because FromDIP depends on its monitor."""
    size = frame.FromDIP(wx.Size(*saved_frame_size_dip()))
    screen = wx.GetClientDisplayRect()
    frame.SetSize(wx.Size(min(size.width, screen.GetWidth()),
                          min(size.height, screen.GetHeight())))
    if settings.WINDOW_MAXIMISED.get():
        # Safe before Show(): the frame comes up maximised rather than
        # visibly resizing.
        frame.Maximize()


def save_window_state(frame):
    """Remember how the window was left. The size is written only when NOT
    maximised: GetSize() on a maximised window reports the maximised size,
    which would become the restore-down size and never shrink back. A
    minimised window is skipped. Windows share one setting; the last closed
    wins."""
    try:
        if frame.IsIconized():
            return
        maximised = frame.IsMaximized()
        changes: dict[settings.Setting, object] = {
            settings.WINDOW_MAXIMISED: maximised}
        if not maximised:
            size = frame.ToDIP(frame.GetSize())
            changes[settings.WINDOW_SIZE] = [int(size.width), int(size.height)]
        settings.save(changes)
    except Exception as exc:
        # A settings write must never stop the window closing.
        log(f"window state not saved: {exc!r}")
