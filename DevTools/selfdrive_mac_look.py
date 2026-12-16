"""Self Drive's Mac reading channel on a real app, without a drive: what
`look` and `read` would hand Claude for each window of the app named.

Read only: it presses nothing, takes no focus and launches nothing. It does
read another app's interface, so ask before running it on one.

Needs Accessibility for the process that runs it, and Screen Recording for
--see, which saves what `see` would send as a PNG in FOLDER.

Run: .venv/bin/python DevTools/selfdrive_mac_look.py APP [--read]
     [--within dialog|focus] [--containing WORDS] [--listen SECONDS]
     [--see FOLDER]
  With no APP, lists every window a drive could choose.
"""

import argparse
import os
import sys
import time

from AppKit import NSApplication


sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "Project"))
from mac.selfdrive.desktop import RehearsalChannel


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("app", nargs="?")
    parser.add_argument("--read", action="store_true")
    parser.add_argument("--within", choices=("dialog", "focus"))
    parser.add_argument("--containing")
    parser.add_argument("--listen", type=float, default=0.0)
    parser.add_argument("--see")
    args = parser.parse_args()
    # Drawing a picture needs the window server connection an app makes.
    NSApplication.sharedApplication()
    channel = RehearsalChannel()
    targets = channel.list_targets()
    if not args.app:
        for target in targets:
            print(target.listing())
        return
    chosen = [t for t in targets if t.app.lower() == args.app.lower()]
    if not chosen:
        sys.exit(f"No window of {args.app}.")
    for target in chosen:
        print(f"== {target.listing()}")
        start = time.monotonic()
        print(channel.describe(target, args.containing, args.within).text)
        print(f"[look took {time.monotonic() - start:.2f} s]")
        if args.read:
            start = time.monotonic()
            print(channel.read(target, containing=args.containing))
            print(f"[read took {time.monotonic() - start:.2f} s]")
        if args.see:
            start = time.monotonic()
            shot = channel.see(target)
            path = os.path.join(args.see, f"see-{target.key}.png")
            with open(path, "wb") as f:
                f.write(shot.png)
            print(f"[see took {time.monotonic() - start:.2f} s] {path}")
            print(shot.legend(target.name))
    if args.listen:
        channel.listen(chosen[0])
        print(f"Listening to {args.app} for {args.listen:g} s")
        time.sleep(args.listen)
        for line in channel.heard():
            print(f"  heard: {line}")
        channel.listen(None)


if __name__ == "__main__":
    main()
