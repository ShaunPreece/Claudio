"""macOS's sign-in entry (`autostart`): a per-user LaunchAgent, so it needs
no admin rights. System Settings lists it under Login Items, where it can be
switched off too. An SMAppService login item cannot pass `--tray`, which is
how a launch at sign-in is told from one by hand.

launchd reads the folder at sign-in, so writing the file is enough for the
next sign-in, and nothing is loaded now: `autostart.start_now` starts the
background when it is wanted sooner. `ProcessType Interactive` keeps launchd
from treating a menu bar app as a background job it may throttle.
"""

import os
import plistlib


LABEL = "io.github.shaunpreece.claudio.background"


def _path():
    return os.path.expanduser(f"~/Library/LaunchAgents/{LABEL}.plist")


def entry_exists():
    return os.path.isfile(_path())


def write_entry(command):
    path = _path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    agent = {"Label": LABEL, "ProgramArguments": list(command),
             "RunAtLoad": True, "ProcessType": "Interactive",
             # Only in a signed-in desktop session, never an SSH one.
             "LimitLoadToSessionType": "Aqua"}
    with open(path, "wb") as f:
        plistlib.dump(agent, f)


def remove_entry():
    try:
        os.remove(_path())
    except FileNotFoundError:
        pass
