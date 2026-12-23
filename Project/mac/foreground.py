"""macOS's foreground (`foreground`): apps, which is what macOS activates. A
handle is an app's pid.

AppKit is asked from the UI thread where it changes this app (activation);
the NSWorkspace and NSRunningApplication reads, and activating another app,
are safe from any thread.
"""

import os
import threading
import time

import wx
from AppKit import (
    NSApplication,
    NSApplicationActivateAllWindows,
    NSRunningApplication,
    NSWorkspace,
)

from applog import log

from . import main_thread
from .selfdrive import apps


SHELL_PROCESSES = frozenset({
    "dock", "loginwindow", "systemuiserver", "controlcenter",
    "notificationcenter", "spotlight"})

# How long `_take_front` may take, and an app is then given to be in front.
_TAKE_WAIT = 1.0
_TAKE_POLL = 0.05


def _app(pid):
    return NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)


def front_window():
    """NSWorkspace keeps this up to date on the main thread, so a caller on
    another thread that must not be told of the app in front a moment ago
    asks through `main_thread.on_main`. Not done here: a caller can be a key
    tap's thread, which must not wait for the main thread."""
    app = NSWorkspace.sharedWorkspace().frontmostApplication()
    if app is None:
        return None
    pid = app.processIdentifier()
    return pid, pid, app.localizedName() or ""


def window_exists(handle):
    """A handle is an app's process, so whether that process is running.
    Asked of the process rather than NSRunningApplication: its list is kept
    up to date on the main thread, and read from the listen lock's watcher
    it can miss a running Claudio window, which ends the lock as if the
    window had closed."""
    if not handle:
        return False
    try:
        os.kill(handle, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        # Another user's process, which exists.
        return True
    return True


def nearest_front(handles):
    """A handle is an app, so the app owning the ordinary window (layer 0)
    nearest the front. The window list is ordered front to back."""
    import Quartz

    wanted = set(handles)
    if not wanted:
        return None
    listed = Quartz.CGWindowListCopyWindowInfo(
        Quartz.kCGWindowListOptionAll
        | Quartz.kCGWindowListExcludeDesktopElements, Quartz.kCGNullWindowID)
    for info in listed or ():
        pid = int(info[Quartz.kCGWindowOwnerPID])
        if info.get(Quartz.kCGWindowLayer) == 0 and pid in wanted:
            return pid
    # An app hidden with Command+H can list no window at all.
    running = [pid for pid in handles if window_exists(pid)]
    return running[0] if running else None


def window_title(handle):
    app = _app(handle) if handle else None
    return (app.localizedName() or "") if app is not None else ""


def _executable_name(url):
    return os.path.basename(url.path()).lower() if url is not None else ""


def process_name(pid):
    app = _app(pid)
    return _executable_name(app.executableURL()) if app is not None else ""


def default_browser():
    """The executable inside the app bundle that opens https links."""
    from Foundation import NSBundle

    path = apps.default_browser_path()
    bundle = NSBundle.bundleWithPath_(path) if path else None
    return _executable_name(bundle.executableURL()) if bundle else ""


def let_any_take_front():
    """Nothing to grant: the system activates the app it opens a link in."""


def windows_of(executable):
    """A handle is an app and its title the app's name, so a page opening in
    an app already running changes nothing here: only the app starting is
    seen."""
    return {app.processIdentifier(): app.localizedName() or ""
            for app in NSWorkspace.sharedWorkspace().runningApplications()
            if _executable_name(app.executableURL()) == executable}


def bring_forward(handle):
    """Activation, then the accessibility API when that is refused: since
    macOS 14 activating another app is ignored unless the caller is in front,
    which the background Claudio never is, and its answer does not say so."""
    if handle == os.getpid():
        return _activate_self(None)
    app = _app(handle)
    if app is None:
        return False
    app.activateWithOptions_(NSApplicationActivateAllWindows)
    if not app.isActive():
        _take_front(handle)
    return _comes_to(app.isActive)


def raise_window(handle):
    return bring_forward(handle), None


def _activate_self(window):
    """Ask for the front, and take it through accessibility when refused.
    From the UI thread, which some callers are on, the take runs on a thread
    of its own: an accessibility call to this process is answered by its UI
    thread, so making it there waits out the call's timeout."""
    if wx.IsMainThread():
        _request_front()
        if window:
            window.Raise()
        if not _is_active():
            threading.Thread(target=_take_front, args=(os.getpid(),),
                             name="take-front", daemon=True).start()
        return _is_active()

    def on_ui_thread():
        _request_front()
        if window:
            window.Raise()

    try:
        main_thread.on_main(on_ui_thread)
    except TimeoutError:
        return False
    return take_front()


def take_front():
    """Make this app frontmost and wait until it is, up to `_TAKE_WAIT`.
    Never on the UI thread: the accessibility request is served by this
    app's own main thread, so made from it, it waits out the timeout."""
    if _is_active():
        return True
    _take_front(os.getpid())
    return _comes_to(_is_active)


def _comes_to(active):
    """Whether `active()` is true within `_TAKE_WAIT`."""
    deadline = time.monotonic() + _TAKE_WAIT
    while time.monotonic() < deadline:
        if active():
            return True
        time.sleep(_TAKE_POLL)
    return False


def _is_active():
    return bool(NSApplication.sharedApplication().isActive())


def _take_front(pid):
    """Make an app frontmost through the accessibility API. Unlike
    `_request_front`, macOS does not let the app in front refuse it. Needs
    the Accessibility permission, which Self Drive and the voice's VoiceOver
    silencing already ask for; without it the call fails and is logged."""
    import ApplicationServices as ax

    try:
        app = ax.AXUIElementCreateApplication(pid)
        ax.AXUIElementSetMessagingTimeout(app, _TAKE_WAIT)
        error = ax.AXUIElementSetAttributeValue(app, "AXFrontmost", True)
    except Exception as exc:
        log(f"foreground: could not take the front: {exc!r}",
            name="foreground")
        return
    if error:
        log(f"foreground: taking the front through accessibility failed, "
            f"error {error}", name="foreground")


def bring_own_forward(window):
    return _activate_self(window)


def _request_front():
    """`activate` on macOS 14 and later, where it is a request the app in
    front may have yielded to (`launcher.grant_foreground`) and is otherwise
    ignored, so `_activate_self` follows it with `_take_front`;
    activateIgnoringOtherApps: before that, which is then deprecated."""
    app = NSApplication.sharedApplication()
    if app.respondsToSelector_("activate"):
        app.activate()
    else:
        app.activateIgnoringOtherApps_(True)


def activate(window):
    """A window that already has the keyboard in the active app is left
    alone: raised again, VoiceOver reads it a second time as if it had just
    arrived, in place of the control focus landed on."""
    if _is_active() and window.IsActive():
        return
    _request_front()
    window.Raise()


def make_way():
    """A MODAL DIALOG FLOATS ABOVE EVERY OTHER APP'S WINDOWS, active or not,
    so a window another process opens over it, such as macOS's prompt for
    Accessibility or Screen Recording, opens behind it and stays there. Each
    of this app's floating windows is put back at the ordinary level, where
    activation decides what is in front, until it is shown modally again."""
    import objc
    from AppKit import NSNormalWindowLevel

    for top in wx.GetTopLevelWindows():
        if not top.IsShown():
            continue
        ns_window = objc.objc_object(c_void_p=top.GetHandle()).window()
        if ns_window is not None and ns_window.level() > NSNormalWindowLevel:
            log(f"foreground: {top.GetTitle()!r} lowered from level "
                f"{ns_window.level()}", name="foreground")
            ns_window.setLevel_(NSNormalWindowLevel)
    return set(_others_on_screen())


def bring_new_forward(before):
    """Activation, not a window: macOS brings forward an app's windows. A
    prompt's process can be a background agent that never activates itself,
    which is why its prompt can sit behind whatever is in front."""
    from .launcher import yield_to

    for number, pid in _others_on_screen().items():
        if number in before:
            continue
        app = _app(pid)
        if app is None:
            continue
        yield_to(app)
        landed = bool(app.activateWithOptions_(NSApplicationActivateAllWindows))
        log(f"foreground: brought {app.localizedName()!r} forward, its new "
            f"window, landed={landed}", name="foreground")
        return True
    return False


# Smaller than any dialog: the menu bar's status items and the like.
_SMALLEST_DIALOG = 80


def _others_on_screen():
    """{window number: owner pid} for the windows of other processes on
    screen that could be a dialog. Owner and size are listed without the
    Screen Recording permission; only titles need it."""
    import Quartz

    own = os.getpid()
    listed = Quartz.CGWindowListCopyWindowInfo(
        Quartz.kCGWindowListOptionOnScreenOnly
        | Quartz.kCGWindowListExcludeDesktopElements, Quartz.kCGNullWindowID)
    found = {}
    for info in listed or ():
        pid = int(info[Quartz.kCGWindowOwnerPID])
        bounds = info.get(Quartz.kCGWindowBounds) or {}
        if (pid == own or info.get(Quartz.kCGWindowLayer, 0) < 0
                or info.get(Quartz.kCGWindowAlpha, 1) == 0
                or bounds.get("Width", 0) < _SMALLEST_DIALOG
                or bounds.get("Height", 0) < _SMALLEST_DIALOG
                or process_name(pid) in SHELL_PROCESSES):
            continue
        found[int(info[Quartz.kCGWindowNumber])] = pid
    return found


def own_handle(window):
    """The process: macOS activates apps, so `front_window` names the app
    in front, never one of its windows."""
    return os.getpid()


def set_listed(listed):
    """A regular app, in Command+Tab and the Dock, or an accessory one,
    in neither. Listed with no window, VoiceOver lands on an app with
    nothing in it."""
    from AppKit import (
        NSApplicationActivationPolicyAccessory,
        NSApplicationActivationPolicyRegular,
    )

    NSApplication.sharedApplication().setActivationPolicy_(
        NSApplicationActivationPolicyRegular if listed
        else NSApplicationActivationPolicyAccessory)
