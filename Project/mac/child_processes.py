"""macOS's rules for the programs Claudio starts (`child_processes`).

A console program has no window of its own on a Mac, and an app bundle's
libraries are found through each binary's own load paths rather than an
inherited search order, so the two Windows fixes have nothing to do here.
"""

import os
import signal
import subprocess


NO_WINDOW = {}
# A new session: no controlling terminal, and out of this process's group, so
# a signal sent to Claudio's group does not reach it.
DETACHED = {"start_new_session": True}


def hide_child_consoles():
    pass


def stop_bundle_leaking_to_children():
    pass


def _children(pid):
    try:
        found = subprocess.run(["pgrep", "-P", str(pid)], capture_output=True,
                               text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return []
    return [int(line) for line in found.stdout.split() if line.isdigit()]


def kill_tree(pid):
    """Children are found by parent pid (`pgrep -P`) rather than by process
    group, because a child that started its own session leaves the group.
    Collected before anything is killed: an orphan is re-parented to launchd
    and can no longer be found."""
    tree, index = [pid], 0
    while index < len(tree):
        tree.extend(_children(tree[index]))
        index += 1
    for each in tree:
        try:
            os.kill(each, signal.SIGKILL)
        except OSError:
            pass
