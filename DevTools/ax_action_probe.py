"""Self Drive on the Mac, probe 2: how much of `activate` and `set_field` the
accessibility API covers without posting keys or clicks.

Without options it only reads: for each window of the apps named, it counts
the elements offering AXPress (and the other activating actions) and the
elements whose AXValue can be set, by role. That says how often a drive can
press and fill in through the API, and how often it must fall back to
CGEvent keys and clicks.

The acting options change the app, so run them only on an app open for the
purpose:
  --press NAME       AXPress the first element named NAME, then report
                     whether the window's tree changed.
  --set NAME TEXT    set the AXValue of the first settable element named
                     NAME to TEXT and read it back: some fields accept the
                     write and ignore it, as a web field without focus can.
  --focus            with --set, sets AXFocused first, which some fields
                     need before they take a value.

Needs Accessibility for the process that runs it.

Run: .venv/bin/python DevTools/ax_action_probe.py APP [--press NAME]
     [--set NAME TEXT [--focus]]
"""

import argparse
import collections
import sys
import time

import ApplicationServices as ax
from AppKit import NSWorkspace

from ax_tree_probe import _ELEMENT_LIMIT, _TIMEOUT, _name, _read


_ACTIVATING = ("AXPress", "AXConfirm", "AXPick", "AXOpen")
# Settable, but a position rather than a field: never what --set means.
_NOT_FIELDS = {"AXScrollBar", "AXValueIndicator", "AXSplitter"}


def _elements(window):
    stack = [window]
    count = 0
    while stack and count < _ELEMENT_LIMIT:
        element = stack.pop()
        count += 1
        yield element
        stack.extend(reversed(_read(element, "AXChildren") or ()))


def _actions(element):
    err, actions = ax.AXUIElementCopyActionNames(element, None)
    return set(actions or ()) if err == ax.kAXErrorSuccess else set()


def _value_settable(element):
    err, settable = ax.AXUIElementIsAttributeSettable(element, "AXValue", None)
    return err == ax.kAXErrorSuccess and bool(settable)


def _survey(window):
    pressable = collections.Counter()
    settable = collections.Counter()
    unnamed_pressable = 0
    for element in _elements(window):
        role = str(_read(element, "AXRole") or "?")
        if _actions(element).intersection(_ACTIVATING):
            pressable[role] += 1
            if not _name(element):
                unnamed_pressable += 1
        if _value_settable(element):
            settable[role] += 1
    print(f"  Window {(_name(window) or '(untitled)')[:60]!r}")
    print(f"    can be pressed: {sum(pressable.values())} "
          f"({unnamed_pressable} with no name): "
          + ", ".join(f"{r} {n}" for r, n in pressable.most_common(8)))
    print(f"    value can be set: {sum(settable.values())}: "
          + ", ".join(f"{r} {n}" for r, n in settable.most_common(8)))


def _find(window, name, want):
    for element in _elements(window):
        if _name(element) == name and want(element):
            return element
    return None


def _snapshot(window):
    return [(str(_read(e, "AXRole")), _name(e)) for e in _elements(window)]


def _press(window, name):
    element = _find(window, name,
                    lambda e: bool(_actions(e).intersection(_ACTIVATING)))
    if element is None:
        print(f"    nothing named {name!r} can be pressed")
        return
    action = next(a for a in _ACTIVATING if a in _actions(element))
    before = _snapshot(window)
    start = time.monotonic()
    err = ax.AXUIElementPerformAction(element, action)
    took = time.monotonic() - start
    time.sleep(0.5)
    changed = _snapshot(window) != before
    print(f"    {action} on {name!r}: error {err}, returned in {took:.3f} s, "
          f"tree changed: {changed}")


def _set(window, name, text, focus):
    element = _find(window, name, lambda e: _value_settable(e) and str(
        _read(e, "AXRole")) not in _NOT_FIELDS)
    if element is None:
        print(f"    nothing named {name!r} has a value that can be set")
        return
    if focus:
        err = ax.AXUIElementSetAttributeValue(element, "AXFocused", True)
        print(f"    AXFocused: error {err}")
    err = ax.AXUIElementSetAttributeValue(element, "AXValue", text)
    time.sleep(0.3)
    after = _read(element, "AXValue")
    print(f"    set {name!r}: error {err}, reads back {after!r}, "
          f"took: {after == text}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("app")
    parser.add_argument("--press")
    parser.add_argument("--set", nargs=2, metavar=("NAME", "TEXT"))
    parser.add_argument("--focus", action="store_true")
    args = parser.parse_args()
    if not ax.AXIsProcessTrusted():
        sys.exit("Accessibility is not allowed for this process.")
    for running in NSWorkspace.sharedWorkspace().runningApplications():
        if str(running.localizedName() or "").lower() != args.app.lower():
            continue
        app = ax.AXUIElementCreateApplication(running.processIdentifier())
        ax.AXUIElementSetMessagingTimeout(app, _TIMEOUT)
        windows = _read(app, "AXWindows") or ()
        print(f"{running.localizedName()}: {len(windows)} window(s)")
        for window in windows:
            _survey(window)
            if args.press:
                _press(window, args.press)
            if args.set:
                _set(window, *args.set, args.focus)
        return
    sys.exit(f"{args.app} is not running.")


if __name__ == "__main__":
    main()
