"""macOS's half of the focus log (`focus_log`): the accessibility
notifications this process posts for VoiceOver, through an AXObserver on
Claudio's own application element, and every change of the app in front.

The whole app is watched, not one window: each Claudio window is a process of
its own, so the app's notifications are that window's and its dialogs'.

An AXObserver needs the Accessibility permission even for its own process
(`stop_reader_permission`). Without it the log says so once and holds the
conversation's own report only.
"""

import os
import threading
import time

from applog import log


# Notifications VoiceOver speaks from or follows focus by. Observed on the
# application element, each arrives for any element in the app.
_NOTIFICATIONS = (
    "AXFocusedUIElementChanged", "AXFocusedWindowChanged",
    "AXMainWindowChanged", "AXWindowCreated", "AXUIElementDestroyed",
    "AXAnnouncementRequested", "AXValueChanged", "AXTitleChanged",
    "AXSelectedTextChanged", "AXSelectedChildrenChanged",
    "AXSelectedRowsChanged", "AXRowCountChanged", "AXLayoutChanged",
    "AXMenuOpened", "AXMenuClosed", "AXCreated",
)
# NSAccessibilityPriorityLevel, as an announcement's AXPriorityKey carries it.
_PRIORITIES = {10: "low", 50: "medium", 90: "high"}
# A text area's value is the whole conversation; a few words say which one.
_VALUE_CHARS = 60
# Reads of our own elements are answered by this process's main thread, which
# `stop` may be holding while it joins, so a read gives up rather than waits.
_READ_TIMEOUT = 0.5


def _read(ax, element, attribute):
    err, value = ax.AXUIElementCopyAttributeValue(element, attribute, None)
    return value if err == ax.kAXErrorSuccess else None


def _describe(ax, element):
    fields = {}
    for key, attribute in (("role", "AXRole"), ("subrole", "AXSubrole"),
                           ("name", "AXTitle"), ("label", "AXDescription")):
        value = _read(ax, element, attribute)
        if value:
            fields[key] = str(value)
    value = _read(ax, element, "AXValue")
    if isinstance(value, str) and value:
        fields["value"] = value[:_VALUE_CHARS]
        fields["length"] = len(value)
    return fields


class EventWatch:
    """An AXObserver for this process, run on a thread of its own so its
    callbacks and attribute reads never wait on the UI thread's run loop;
    `late` in each record is how far a record trails its notification.

    `root` is unused: the app is the unit macOS reports by."""

    def __init__(self, root, write):
        self._write = write
        # Set when nothing could be watched, as before Accessibility is
        # allowed, so the log can try again once it is (`FocusLog.watch`).
        self.failed = False
        self._ready = threading.Event()
        self._run_loop = None
        self._thread = threading.Thread(
            target=self._observe, daemon=True, name="focus-log-observer")
        self._workspace_token = None

    def start(self):
        self._thread.start()
        self._ready.wait(2.0)
        self._watch_front_app()

    def stop(self):
        self._unwatch_front_app()
        if self._run_loop is not None:
            import CoreFoundation as cf

            cf.CFRunLoopStop(self._run_loop)
        self._thread.join(2.0)

    # ---- this app's accessibility notifications ------------------------------

    def _observe(self):
        try:
            import ApplicationServices as ax
            import CoreFoundation as cf

            import stop_reader_permission

            if not stop_reader_permission.granted():
                self.failed = True
                self._write("winevent", {
                    "error": "Accessibility is not allowed for Claudio, so "
                             "no notifications are watched"})
                return
            pid = os.getpid()
            app = ax.AXUIElementCreateApplication(pid)
            ax.AXUIElementSetMessagingTimeout(app, _READ_TIMEOUT)
            import objc

            # PyObjC passes only a function declared with the C callback's
            # signature, never a bound method.
            @objc.callbackFor(ax.AXObserverCreateWithInfoCallback)
            def callback(observer, element, notification, info, refcon):
                self._on_notification(element, notification, info)

            err, observer = ax.AXObserverCreateWithInfoCallback(
                pid, callback, None)
            if err != ax.kAXErrorSuccess:
                self.failed = True
                self._write("winevent", {"error": f"AXObserverCreate {err}"})
                return
            refused = []
            for name in _NOTIFICATIONS:
                if ax.AXObserverAddNotification(observer, app, name,
                                                None) != ax.kAXErrorSuccess:
                    refused.append(name)
            if refused:
                self._write("winevent", {"refused": ", ".join(refused)})
            self._run_loop = cf.CFRunLoopGetCurrent()
            cf.CFRunLoopAddSource(self._run_loop,
                                  ax.AXObserverGetRunLoopSource(observer),
                                  cf.kCFRunLoopDefaultMode)
        except Exception as exc:
            log(f"focus log: observer not started: {exc!r}")
            self._write("winevent", {"error": f"observer not started: {exc}"})
            return
        finally:
            self._ready.set()
        cf.CFRunLoopRun()

    def _on_notification(self, element, notification, info):
        at = time.monotonic()
        try:
            import ApplicationServices as ax

            fields = {"event": str(notification)}
            if notification == "AXAnnouncementRequested" and info:
                fields["text"] = str(info.get("AXAnnouncementKey", ""))
                priority = info.get("AXPriorityKey")
                if priority is not None:
                    fields["priority"] = _PRIORITIES.get(int(priority),
                                                         int(priority))
            elif notification != "AXUIElementDestroyed":
                # A destroyed element has nothing left to read.
                fields.update(_describe(ax, element))
            fields["late"] = round(time.monotonic() - at, 3)
            self._write("winevent", fields)
        except Exception as exc:
            # An exception escaping a PyObjC callback goes to stderr, which
            # the app started from Finder does not have.
            self._write("winevent", {"error": str(exc)})

    # ---- the app in front ----------------------------------------------------

    def _watch_front_app(self):
        from AppKit import NSWorkspace, NSWorkspaceDidActivateApplicationNotification

        own = os.getpid()

        def activated(note):
            try:
                app = note.userInfo().get("NSWorkspaceApplicationKey")
                self._write("winevent", {
                    "event": "foreground",
                    "title": str(app.localizedName()) if app else None,
                    "ours": bool(app) and app.processIdentifier() == own})
            except Exception as exc:
                self._write("winevent", {"error": str(exc)})

        center = NSWorkspace.sharedWorkspace().notificationCenter()
        self._workspace_token = center.addObserverForName_object_queue_usingBlock_(
            NSWorkspaceDidActivateApplicationNotification, None, None,
            activated)

    def _unwatch_front_app(self):
        if self._workspace_token is None:
            return
        from AppKit import NSWorkspace

        NSWorkspace.sharedWorkspace().notificationCenter().removeObserver_(
            self._workspace_token)
        self._workspace_token = None
