"""What the target says to VoiceOver on its own: its
AXAnnouncementRequested notifications and its live regions, heard through an
AXObserver on its app. The Mac counterpart of `win/selfdrive/announcements.py`.

  - AN OBSERVER ON ANOTHER APP HEARS ITS ANNOUNCEMENTS, text and priority
    both (DevTools/ax_announce_probe.py).
  - A WEB PAGE'S LIVE REGION IS NOT AN ANNOUNCEMENT. Safari posts
    AXLiveRegionChanged for a role="alert" that fills, with no text: the
    words are read from the region (DevTools/ax_announce_probe.py Safari,
    with DevTools/selfdrive_form.html's password alert).
  - THE WHOLE APP IS WATCHED, not one window: macOS reports by app, and a
    dialog the target opens is a window of its own in the same app.
  - ITS OWN THREAD AND RUN LOOP. The observer's callbacks arrive on the run
    loop its source is added to, and the drive's threads run none.
"""

import threading

from applog import log
from selfdrive.heard import Heard

from . import ax as reading


# How long registration is given before the drive goes on without it.
_START_TIMEOUT = 5.0
# How often the listening thread's run loop wakes to check for `stop`.
_POLL = 0.25

_LIVE_REGION = "AXLiveRegionChanged"
_NOTIFICATIONS = ("AXAnnouncementRequested", _LIVE_REGION)
# The most elements of one live region read for its words.
_REGION_LIMIT = 50


def region_text(element):
    """The words of a live region: its static texts in reading order, or
    its own value when it holds no text of its own."""
    words = [reading._text(reading.read(part, "AXValue"))
             for part in reading.walk_all(element, _REGION_LIMIT)
             if reading.read(part, "AXRole") == "AXStaticText"]
    return " ".join(word for word in words if word) or reading._text(
        reading.read(element, "AXValue"))


class Listener(Heard):
    """Collects what one app announces, from `start` until `stop`, for
    `take` (`selfdrive.heard`)."""

    def __init__(self, pid):
        super().__init__()
        self._pid = pid
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._thread = None
        # Held for as long as the observer can call it: a callback whose
        # Python object has been freed takes the whole process down.
        self._callback = None

    def start(self):
        self._thread = threading.Thread(target=self._listen, daemon=True,
                                        name="selfdrive-announcements")
        self._thread.start()
        if not self._ready.wait(_START_TIMEOUT):
            log("announcements: registration did not finish in time")

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(_START_TIMEOUT)
            self._thread = None

    def _listen(self):
        try:
            import ApplicationServices as ax
            import CoreFoundation as cf
            import objc

            # PyObjC passes only a function declared with the C callback's
            # signature, never a bound method.
            @objc.callbackFor(ax.AXObserverCreateWithInfoCallback)
            def callback(observer, element, notification, info, refcon):
                if notification == _LIVE_REGION:
                    self._on_live_region(element)
                else:
                    self._on_announcement(info)

            self._callback = callback
            err, observer = ax.AXObserverCreateWithInfoCallback(
                self._pid, callback, None)
            if err != ax.kAXErrorSuccess:
                log(f"announcements: no observer for {self._pid}: {err}")
                return
            app = ax.AXUIElementCreateApplication(self._pid)
            watched = []
            for name in _NOTIFICATIONS:
                err = ax.AXObserverAddNotification(observer, app, name, None)
                if err == ax.kAXErrorSuccess:
                    watched.append(name)
                else:
                    log(f"announcements: {name} not watched for {self._pid}, "
                        f"error {err}")
            if not watched:
                log(f"announcements: not watching {self._pid}")
                return
            source = ax.AXObserverGetRunLoopSource(observer)
            cf.CFRunLoopAddSource(cf.CFRunLoopGetCurrent(), source,
                                  cf.kCFRunLoopDefaultMode)
            self._ready.set()
            while not self._stop.is_set():
                cf.CFRunLoopRunInMode(cf.kCFRunLoopDefaultMode, _POLL, False)
            for name in watched:
                ax.AXObserverRemoveNotification(observer, app, name)
            cf.CFRunLoopRemoveSource(cf.CFRunLoopGetCurrent(), source,
                                     cf.kCFRunLoopDefaultMode)
        except Exception as exc:
            log(f"announcements: listening failed: {exc}")
        finally:
            self._ready.set()

    def _on_live_region(self, element):
        # Nothing may raise out of an observer callback.
        try:
            self._keep(region_text(element))
        except Exception as exc:
            log(f"announcements: live region not kept: {exc}")

    def _on_announcement(self, info):
        # Nothing may raise out of an observer callback.
        try:
            if info:
                self._keep(str(info.get("AXAnnouncementKey") or ""))
        except Exception as exc:
            log(f"announcements: announcement not kept: {exc}")
