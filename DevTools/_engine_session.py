"""What the checks that drive the real CLI share: the SDK options that run
the same Claude Code as the app, the Engine's events recorded as they arrive,
and a wait on them.

Importing this module puts `Project` on the path, so it has to be imported
before anything from the app.
"""

import os
import sys
import threading
import time

from claude_agent_sdk import ClaudeAgentOptions


sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "Project"))

import engine
import engine_events as ev


# The folder the checks send their prompts to. Their turns write files and
# run commands, so it is never a real project.
SANDBOX = os.path.expandvars(r"%USERPROFILE%\ClaudeSandbox")


def cli_path():
    """The user's own claude.exe, the one the app runs. Exits when Claude
    Code is not installed: given no path, the SDK silently runs the copy
    bundled in its package, and a check would measure a different Claude
    Code from the app's."""
    path = engine.system_cli_path()
    if path is None:
        raise SystemExit("Claude Code is not installed, so there is no CLI "
                         "to check.")
    return path


def options(**fields):
    """SDK options for a check: the app's Claude Code, in the sandbox.
    `fields` are further `ClaudeAgentOptions` fields, `cwd` included."""
    return ClaudeAgentOptions(**{"cwd": SANDBOX, "cli_path": cli_path(),
                                 **fields})


class Events:
    """Every event an Engine reports, in order, with a wait on them.

    Pass `on_event` to the Engine. `on_each(event)`, when given, runs for
    each event before it is recorded, under the same lock, so it can print
    the event or feed a task board.
    """

    def __init__(self, on_each=None):
        self.log = []
        self._on_each = on_each
        self._arrived = threading.Condition()

    def on_event(self, event):
        with self._arrived:
            if self._on_each is not None:
                self._on_each(event)
            self.log.append(event)
            self._arrived.notify_all()

    def mark(self):
        """The current end of the log, for `since`."""
        return len(self.log)

    def since(self, mark, event_type):
        """The events of `event_type` recorded after `mark`."""
        return [e for e in self.log[mark:] if isinstance(e, event_type)]

    def wait_for(self, predicate, seconds):
        """Wait until `predicate()` is true. Returns False if `seconds` pass
        first."""
        deadline = time.monotonic() + seconds
        with self._arrived:
            while not predicate():
                left = deadline - time.monotonic()
                if left <= 0:
                    return False
                self._arrived.wait(left)
        return True

    def turn(self, eng, text, seconds=120):
        """Send `text` to `eng` and wait up to `seconds` for the turn to end,
        which is when the last Busy since sending says not busy. Returns the
        mark taken before sending, for `since`."""
        mark = self.mark()
        eng.send(text)
        self.wait_for(lambda: (busy := self.since(mark, ev.Busy))
                      and not busy[-1].busy, seconds)
        return mark


async def approve(tool_name, tool_input, ctx):
    """A permission handler that allows every tool."""
    return True
