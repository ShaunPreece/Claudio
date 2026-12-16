"""Starting the background Claudio (the Project Launcher and the assistant) when
the user signs in. Whether it should be on follows from the two switches in
`background.py`; this module only reads and writes the sign-in entry.

`start_now` also starts one on demand, when the process is wanted for
something that is not a sign-in feature: the Assistant with both switches off,
or voice input, which runs only while a Claudio window is open.
"""

import os
import subprocess
import sys

from applog import log
from child_processes import DETACHED
from launcher import REMOTE_CONTROL_ENV, app_command, grant_foreground


# The platform supplies the sign-in entry:
#   - `entry_exists()`: whether there is one. Never raises.
#   - `write_entry(command)`: make it start `command`, a list. Raises OSError.
#   - `remove_entry()`: delete it; absent is not a failure. Raises OSError.
if sys.platform == "win32":
    from win.autostart import entry_exists, remove_entry, write_entry
elif sys.platform == "darwin":
    from mac.autostart import entry_exists, remove_entry, write_entry
else:
    raise ImportError(f"No sign-in entry for {sys.platform}: the Windows one "
                      "is win/autostart.py")


TRAY_ARG = "--tray"
# Added to TRAY_ARG for a background started to open the assistant's window,
# so it comes up shown rather than waiting in the notification area. Never in
# the sign-in entry: sign-in opens nothing.
ASSISTANT_ARG = "--assistant"


def launch_command():
    """The command that starts this copy of Claudio in the background, as a
    list."""
    return [*app_command(), TRAY_ARG]


def is_enabled():
    return entry_exists()


def set_enabled(on):
    """Add or remove the sign-in entry. Raises OSError if the system refuses."""
    if on:
        write_entry(launch_command())
    else:
        remove_entry()


def claim_for_this_copy():
    """Point an existing entry at this executable. An installed build calls it
    at startup, so an entry written by another copy (a source run, or an
    install since moved) cannot leave sign-in starting the wrong program while
    the setting reads as on. Source runs never call it, or a dev window would
    take the entry from the installed app."""
    if not getattr(sys, "frozen", False) or not is_enabled():
        return
    try:
        set_enabled(True)
    except OSError as exc:
        log(f"could not point the sign-in entry at this copy: {exc}",
            name="background")


def restores_missing():
    """Whether a window opening should start the background Claudio because
    sign-in is set to start it: the installer closes the background along with
    every window and relaunches only a window, and a crashed background
    otherwise stays gone until the next sign-in. `background.start_for_window`
    acts on it. Never for a source run, or a dev window would start a dev
    background."""
    return bool(getattr(sys, "frozen", False)) and is_enabled()


def start_now(show_assistant=False):
    """Start the background Claudio without waiting for the next sign-in. A
    second one exits at once (locks.claim_background), so this is safe to call
    when one may already be running. `show_assistant` opens the assistant's
    window as it starts, for the Assistant with both switches off."""
    env = dict(os.environ)
    # This window's own start folder and Remote Control request are its own.
    env.pop("CLAUDE_START_DIR", None)
    env.pop(REMOTE_CONTROL_ENV, None)
    cmd = launch_command()
    if show_assistant:
        cmd = cmd + [ASSISTANT_ARG]
    process = subprocess.Popen(cmd, env=env, cwd=os.path.dirname(cmd[0]),
                               close_fds=True, **DETACHED)
    if show_assistant:
        # The window that asked is in front, so it can hand the new process
        # the right to raise the assistant's window; without it the window
        # opens behind, silently.
        grant_foreground(process.pid)
