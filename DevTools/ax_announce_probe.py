"""Self Drive on the Mac, probe 3: whether an AXObserver on ANOTHER app
receives its AXAnnouncementRequested notifications, which is what
`announcements` needs to report what an app said to VoiceOver.

Watches the app named for a while and prints every notification below with
its time, and an announcement's text and priority. Read only: it registers
an observer and nothing else. Make the app announce something while it runs
(Claudio says a line when a reply arrives).

Needs Accessibility for the process that runs it.

Run: .venv/bin/python DevTools/ax_announce_probe.py APP [--seconds N]
"""

import argparse
import sys
from datetime import datetime

import ApplicationServices as ax
import CoreFoundation as cf
import objc
from AppKit import NSWorkspace


_NOTIFICATIONS = (
    "AXAnnouncementRequested", "AXFocusedUIElementChanged",
    "AXFocusedWindowChanged", "AXWindowCreated", "AXValueChanged",
    "AXTitleChanged", "AXLayoutChanged", "AXLiveRegionChanged",
    "AXLiveRegionCreated",
)
_PRIORITIES = {10: "low", 50: "medium", 90: "high"}


def _stamp():
    return datetime.now().strftime("%H:%M:%S.%f")[:-3]


@objc.callbackFor(ax.AXObserverCreateWithInfoCallback)
def _callback(observer, element, notification, info, refcon):
    line = f"{_stamp()} {notification}"
    if info:
        text = info.get("AXAnnouncementKey")
        priority = info.get("AXPriorityKey")
        if text is not None:
            line += f" {str(text)!r}"
        if priority is not None:
            line += f" priority {_PRIORITIES.get(int(priority), priority)}"
    print(line, flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("app")
    parser.add_argument("--seconds", type=float, default=60.0)
    args = parser.parse_args()
    if not ax.AXIsProcessTrusted():
        sys.exit("Accessibility is not allowed for this process.")
    pids = [r.processIdentifier()
            for r in NSWorkspace.sharedWorkspace().runningApplications()
            if str(r.localizedName() or "").lower() == args.app.lower()]
    if not pids:
        sys.exit(f"{args.app} is not running.")
    # Claudio runs a process per window, all under one name, so every one
    # is watched.
    observers = []
    for pid in pids:
        err, observer = ax.AXObserverCreateWithInfoCallback(
            pid, _callback, None)
        if err != ax.kAXErrorSuccess:
            print(f"pid {pid}: AXObserverCreate error {err}")
            continue
        app = ax.AXUIElementCreateApplication(pid)
        refused = [n for n in _NOTIFICATIONS
                   if ax.AXObserverAddNotification(observer, app, n, None)
                   != ax.kAXErrorSuccess]
        print(f"pid {pid}: watching; refused: {refused or 'none'}", flush=True)
        cf.CFRunLoopAddSource(cf.CFRunLoopGetCurrent(),
                              ax.AXObserverGetRunLoopSource(observer),
                              cf.kCFRunLoopDefaultMode)
        observers.append(observer)
    print(f"{_stamp()} listening for {args.seconds:g} s", flush=True)
    cf.CFRunLoopRunInMode(cf.kCFRunLoopDefaultMode, args.seconds, False)
    print(f"{_stamp()} done", flush=True)


if __name__ == "__main__":
    main()
