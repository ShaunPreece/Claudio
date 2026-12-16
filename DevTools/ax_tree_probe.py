"""Self Drive on the Mac, probe 1: how much of another app's interface the
accessibility API exposes, which decides how far `look` gets before a drive
needs `see`.

For each running app with windows (or only the apps named), walks each
window's AX tree and prints the element count, the roles, how many elements
carry a name and a frame, the depth and how long the walk took. Read only: it
presses nothing, takes no focus and launches nothing, so open the apps to
measure first.

Chrome and Electron apps build their tree only for a client that asks, as
VoiceOver does by setting AXEnhancedUserInterface (Chrome) or
AXManualAccessibility (Electron) on the app element. `--ask` sets both,
walks again and puts back what was there. It writes to the app, so it is off
by default.

Needs Accessibility for the process that runs it (the terminal, or Claudio
when Claude runs it).

Run: .venv/bin/python DevTools/ax_tree_probe.py [app name ...] [--ask] [--dump N]
  --dump N  also prints the first N elements of each window as an outline.
"""

import argparse
import collections
import time

import ApplicationServices as ax
from AppKit import NSApplicationActivationPolicyRegular, NSWorkspace


# Per element read; a hung app costs this, not the whole probe.
_TIMEOUT = 1.0
# A window past this many elements is a list or a web page; the count stops
# here rather than walking it for minutes.
_ELEMENT_LIMIT = 5000
_NAME_ATTRIBUTES = ("AXTitle", "AXDescription", "AXValue", "AXHelp")
# Nearly every element offers AXShowMenu and AXScrollToVisible, so only these
# count as something a drive could activate.
_ACTIVATING = {"AXPress", "AXConfirm", "AXPick", "AXIncrement", "AXDecrement",
               "AXOpen"}


def _read(element, attribute):
    err, value = ax.AXUIElementCopyAttributeValue(element, attribute, None)
    return value if err == ax.kAXErrorSuccess else None


def _name(element):
    for attribute in _NAME_ATTRIBUTES:
        value = _read(element, attribute)
        if isinstance(value, str) and value.strip():
            return value.strip()
    title_element = _read(element, "AXTitleUIElement")
    if title_element is not None:
        value = _read(title_element, "AXValue")
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _has_frame(element):
    return (_read(element, "AXPosition") is not None
            and _read(element, "AXSize") is not None)


def _walk(window, dump):
    roles = collections.Counter()
    named = framed = actionable = 0
    depth_max = 0
    outline = []
    stack = [(window, 0)]
    count = 0
    while stack and count < _ELEMENT_LIMIT:
        element, depth = stack.pop()
        count += 1
        depth_max = max(depth_max, depth)
        role = str(_read(element, "AXRole") or "?")
        roles[role] += 1
        name = _name(element)
        if name:
            named += 1
        if _has_frame(element):
            framed += 1
        err, actions = ax.AXUIElementCopyActionNames(element, None)
        if err == ax.kAXErrorSuccess and _ACTIVATING.intersection(actions or ()):
            actionable += 1
        if len(outline) < dump:
            outline.append(f"{'  ' * depth}{role} {name[:60]!r}")
        children = _read(element, "AXChildren") or ()
        stack.extend((child, depth + 1) for child in reversed(children))
    return {"count": count, "capped": bool(stack), "roles": roles,
            "named": named, "framed": framed, "actionable": actionable,
            "depth": depth_max, "outline": outline}


def _report(window, dump):
    title = _name(window) or "(untitled)"
    start = time.monotonic()
    result = _walk(window, dump)
    seconds = time.monotonic() - start
    count = result["count"]
    capped = " (stopped at the limit)" if result["capped"] else ""
    print(f"  Window {title[:60]!r}: {count} elements{capped} in "
          f"{seconds:.2f} s, depth {result['depth']}")
    print(f"    named {result['named']}, with a frame {result['framed']}, "
          f"that can be pressed {result['actionable']}")
    top = ", ".join(f"{role} {n}" for role, n in result["roles"].most_common(8))
    print(f"    roles: {top}")
    for line in result["outline"]:
        print(f"      {line}")


def _windows(app):
    return _read(app, "AXWindows") or ()


def _probe(running, ask, dump):
    name = running.localizedName()
    app = ax.AXUIElementCreateApplication(running.processIdentifier())
    ax.AXUIElementSetMessagingTimeout(app, _TIMEOUT)
    windows = _windows(app)
    print(f"{name}: {len(windows)} window(s)")
    for window in windows:
        _report(window, dump)
    if not ask:
        return
    saved = {attr: _read(app, attr)
             for attr in ("AXEnhancedUserInterface", "AXManualAccessibility")}
    for attr in saved:
        ax.AXUIElementSetAttributeValue(app, attr, True)
    try:
        # Chrome builds its tree a moment after being asked.
        time.sleep(1.0)
        print(f"{name}, after asking for the full tree:")
        for window in _windows(app):
            _report(window, dump)
    finally:
        for attr, value in saved.items():
            ax.AXUIElementSetAttributeValue(app, attr, bool(value))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("apps", nargs="*")
    parser.add_argument("--ask", action="store_true")
    parser.add_argument("--dump", type=int, default=0)
    args = parser.parse_args()
    if not ax.AXIsProcessTrusted():
        raise SystemExit("Accessibility is not allowed for this process.")
    wanted = {a.lower() for a in args.apps}
    for running in NSWorkspace.sharedWorkspace().runningApplications():
        if running.activationPolicy() != NSApplicationActivationPolicyRegular:
            continue
        name = str(running.localizedName() or "")
        if wanted and name.lower() not in wanted:
            continue
        _probe(running, args.ask, args.dump)


if __name__ == "__main__":
    main()
