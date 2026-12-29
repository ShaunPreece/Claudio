"""macOS's foreground hand-over (`launcher`).

Since macOS 14 activation is cooperative: an app's request to come to the
front is granted only if the app in front yields to it
(`yieldActivationToApplication:`). A process just started is not yet an
application that can be yielded to, so the yield waits until macOS lists it.
"""

import threading
import time

from applog import log


# How long a new process has to become an application before the hand-over
# is given up: a cold start of Python, wx and the app takes a few seconds.
_LISTED_WAIT_S = 15
_LISTED_POLL_S = 0.1


def _app_for(pid):
    from AppKit import NSRunningApplication

    return NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)


def yield_to(app):
    """On the UI thread, let `app` take the front from this one."""
    from AppKit import NSApplication

    ns_app = NSApplication.sharedApplication()
    if ns_app.respondsToSelector_("yieldActivationToApplication:"):
        ns_app.yieldActivationToApplication_(app)


def grant_foreground(pid, done=None):
    """Off the calling thread: the wait for the new process to be listed
    must not hold up the window that started it. `done()`, on the UI
    thread, once the front is handed over or given up on."""
    from PyObjCTools import AppHelper

    def hand_over():
        app = None
        try:
            give_up = time.monotonic() + _LISTED_WAIT_S
            app = _app_for(pid)
            while app is None and time.monotonic() < give_up:
                time.sleep(_LISTED_POLL_S)
                app = _app_for(pid)
        except Exception as exc:
            # Costs only focus, which Command+Tab fixes; never block the window.
            log(f"foreground: could not yield to {pid}: {exc!r}")
        AppHelper.callAfter(finish, app)

    def finish(app):
        try:
            if app is not None:
                yield_to(app)
        finally:
            if done is not None:
                done()

    threading.Thread(target=hand_over, name="foreground-yield",
                     daemon=True).start()


def claim_foreground():
    """Take the front before the window exists, so it opens in the active
    app and becomes key the ordinary way: VoiceOver then announces it as a
    new dialog, by its title. A window forced forward once shown is
    announced only by the control focus lands on. On the UI thread, as for
    a launch from Finder or the Dock, which macOS already puts in front,
    there is nothing to do and no way to wait."""
    if threading.current_thread() is threading.main_thread():
        return
    try:
        from mac.foreground import take_front

        if not take_front():
            log("foreground: could not claim the front for a window")
    except Exception as exc:
        log(f"foreground: could not claim the front: {exc!r}")


def accept_foreground(window, asked_for=False):
    """`asked_for` changes nothing: a yield does not lapse when the user goes
    on typing, as Windows' grant does."""
    from mac.foreground import activate

    activate(window)
