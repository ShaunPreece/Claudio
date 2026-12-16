"""What every program Claudio starts inherits from it, and how it starts them.
That is the Claude Code CLI, and through it every command Claude runs, plus
the updater's and Self Drive's launches.

The platform supplies:
  - `NO_WINDOW`: keyword arguments for `subprocess` that start a console
    program with no window of its own.
  - `DETACHED`: keyword arguments for `subprocess.Popen` that start a program
    which outlives this one and is not tied to its console or signals.
  - `hide_child_consoles()`: make the Agent SDK's launch of the CLI windowless
    too. Idempotent.
  - `stop_bundle_leaking_to_children()`: keep a frozen build's own libraries
    out of every child process. Idempotent; must run before any window is
    built and before the CLI starts.
  - `kill_tree(pid)`: end a process and every process it started. Never
    raises.
"""

import sys


if sys.platform == "win32":
    from win.child_processes import (
        DETACHED,
        NO_WINDOW,
        hide_child_consoles,
        kill_tree,
        stop_bundle_leaking_to_children,
    )
elif sys.platform == "darwin":
    from mac.child_processes import (
        DETACHED,
        NO_WINDOW,
        hide_child_consoles,
        kill_tree,
        stop_bundle_leaking_to_children,
    )
else:
    raise ImportError(f"No child process rules for {sys.platform}: the Windows "
                      "ones are win/child_processes.py")
