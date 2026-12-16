"""Which control makes `look`'s numbers move in an app's window: walks the
window the way `look` numbers it (`mac.selfdrive.ax._numbered`) several
times and prints each control that comes or goes between one walk and the
next, with its size and parent.

Read only: no keys, no clicks, no focus moved. Needs Accessibility for the
process that runs it.

Run: .venv/bin/python DevTools/ax_renumber_probe.py APP [--walks N] [--gap S]
"""

import argparse
import difflib
import os
import sys
import time


sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "Project"))

import ApplicationServices as axapi
from AppKit import NSWorkspace

from mac.selfdrive import ax


def _window(app_name):
    for running in NSWorkspace.sharedWorkspace().runningApplications():
        if str(running.localizedName() or "").lower() == app_name.lower():
            app = ax.app_element(running.processIdentifier())
            windows = ax.read(app, "AXWindows") or ()
            if windows:
                return windows[0], app
    sys.exit(f"No window of {app_name} found.")


def _describe(element, role, name):
    found = ax.frame(element)
    size = (f"{found[2]:.0f}x{found[3]:.0f} at {found[0]:.0f},{found[1]:.0f}"
            if found else "no frame")
    parent = ax.read(element, "AXParent")
    parent_role = ax.read(parent, "AXRole") if parent is not None else None
    ident = ax.read(element, "AXIdentifier") or ""
    return (f"{role} '{name}' {size}, subrole {ax.read(element, 'AXSubrole')}"
            f", parent {parent_role}, id {ident!r}")


def _walk(window, app):
    started = time.monotonic()
    found = [(element, role, name)
             for element, role, name, _popup in ax._numbered(window, app)]
    return found, time.monotonic() - started


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("app")
    parser.add_argument("--walks", type=int, default=20)
    parser.add_argument("--gap", type=float, default=0.5)
    args = parser.parse_args()
    if not axapi.AXIsProcessTrusted():
        sys.exit("Accessibility is not allowed for this process.")
    window, app = _window(args.app)
    print(f"Window: {ax.name_of(window)!r}", flush=True)
    previous = None
    for walk in range(1, args.walks + 1):
        found, took = _walk(window, app)
        keys = [(role, name) for _e, role, name in found]
        print(f"walk {walk}: {len(found)} controls, {took:.2f} s", flush=True)
        if previous is not None:
            old_found, old_keys = previous
            matcher = difflib.SequenceMatcher(a=old_keys, b=keys,
                                              autojunk=False)
            for op, a1, a2, b1, b2 in matcher.get_opcodes():
                if op == "equal":
                    continue
                for i in range(a1, a2):
                    print(f"  gone   #{i + 1}: "
                          f"{_describe(*old_found[i])}", flush=True)
                for i in range(b1, b2):
                    print(f"  new    #{i + 1}: {_describe(*found[i])}",
                          flush=True)
        previous = (found, keys)
        time.sleep(args.gap)


if __name__ == "__main__":
    main()
