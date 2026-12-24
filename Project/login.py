"""Signing in to Claude Code without a terminal: `claude auth login --claudeai`
run hidden, with its standard streams on pipes.

What it does on pipes (measured on Claude Code 2.1.292): opens the browser at
the sign-in page by itself, prints a fallback sign-in address within a fraction
of a second, then waits on stdin at "Paste code here if prompted >" for the
code the page shows when the browser cannot hand the login back by itself.
A wrong code is answered with a line saying so, and the prompt waits for
another (measured on Claude Code 2.1.319).

NONE OF THAT TEXT IS A CONTRACT. A request for a machine-readable login was
closed as not planned, so the printed wording can change in any release. The
outcome is therefore never read from the output: success is the process
exiting cleanly or the saved login changing (`updater.stored_login_signature`:
a credentials file on Windows, a keychain item on a Mac), and the caller
confirms it with `claude auth status`. The output supplies only the fallback
address, which is a convenience if it goes missing, and the reply to a pasted
code, which is passed on word for word and never interpreted.

A login that is stopped before it is approved leaves the saved credentials
untouched, so cancelling cannot sign anybody out.
"""

import re
import subprocess
import threading
import time

import updater
from applog import log as _trace
from child_processes import NO_WINDOW, kill_tree


def log(line):
    _trace(line, name="signin")

# How long the process gets to show any sign of life before the caller is
# told it did not start. The fallback address arrives in under a second.
START_TIMEOUT = 10.0

# How long the process gets to exit after the saved login changes. It may
# still be waiting for a keypress that a terminal user would give it.
_EXIT_GRACE = 3.0

_POLL = 0.25
_URL = re.compile(r"https://\S+")


class LoginError(Exception):
    """The login could not be started at all."""


class Login:
    """One run of the login, from start to a finished outcome.

    `on_change()` is called, on a worker thread, whenever `url`, `started`,
    `reply` or `finished` changes; a UI caller marshals inside it. `reply` is
    the first line printed after the latest code, and `replies` counts them.
    After `finished`, `succeeded` is True or False and `output` holds what the
    process printed.
    """

    def __init__(self, on_change, command=None):
        """`command` replaces the real CLI, for tests."""
        self._on_change = on_change
        self._command = command
        self._process = None
        self._lock = threading.Lock()
        self._buffer = ""
        self.output = []
        self.url = None
        # Where the reply to a submitted code starts in the unfinished line:
        # the prompt it answers ends without a newline, so it shares the line.
        self._reply_from = None
        self.reply = ""
        self.replies = 0
        self.started = False
        self.finished = False
        self.succeeded = None
        self.cancelled = False

    def start(self):
        command = self._command
        if command is None:
            # The real .exe, not a .cmd shim, whose extra cmd.exe hop would
            # sit between the pipes and the CLI.
            exe = updater.resolve_cli_exe()
            if not exe:
                raise LoginError("Claude Code is not installed on this machine.")
            command = [exe, "auth", "login", "--claudeai"]
        self._before = updater.stored_login_signature()
        try:
            process = subprocess.Popen(
                command,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                **NO_WINDOW,
            )
        except OSError as exc:
            raise LoginError(f"Could not run Claude Code: {exc}") from exc
        # start() runs off the UI thread, so Cancel can arrive while it is
        # still finding Claude Code: the process must not outlive that.
        with self._lock:
            self._process = process
            cancelled = self.cancelled
        if cancelled:
            self._kill()
            return
        self._started_at = time.monotonic()
        threading.Thread(target=self._read, name="login-read",
                         daemon=True).start()
        threading.Thread(target=self._watch, name="login-watch",
                         daemon=True).start()

    def submit_code(self, code):
        """Pass the code the sign-in page showed to the waiting process.
        Returns False if the process is no longer there to take it."""
        code = (code or "").strip()
        if not code or self.finished or self._process is None:
            return False
        with self._lock:
            # The prompt ends without a newline, so the reply lands on the
            # prompt's own line: it is read from this offset, not line start.
            self._reply_from = len(self._buffer)
        try:
            self._process.stdin.write((code + "\n").encode("utf-8"))
            self._process.stdin.flush()
        except OSError:
            return False
        return True

    def cancel(self):
        """Stop the login. Credentials are untouched unless it already
        succeeded."""
        with self._lock:
            self.cancelled = True
        self._kill()

    # ---- worker threads --------------------------------------------------

    def _read(self):
        """Collect output in chunks, not lines: the code prompt ends without a
        newline, and a line reader would sit on it until the process exits.
        Only whole lines are searched, so an address split across two chunks
        is never taken half read."""
        stream = self._process.stdout
        while True:
            try:
                chunk = stream.read1(4096)
            except (OSError, ValueError):
                break
            if not chunk:
                break
            with self._lock:
                self._buffer += chunk.decode("utf-8", "replace")
                *lines, self._buffer = self._buffer.split("\n")
                changed = any([self._take(line) for line in lines])
                changed = self._take_reply(lines) or changed
                if not self.started:
                    self.started = changed = True
            if changed:
                self._notify()
        with self._lock:
            self._take(self._buffer)
            self._buffer = ""

    def _take(self, line):
        """Record one line of output. True if it brought the address."""
        line = line.rstrip()
        if not line:
            return False
        self.output.append(line)
        log(f"output: {line}")
        found = _URL.search(line)
        if found and self.url is None:
            self.url = found.group(0)
            return True
        return False

    def _take_reply(self, lines):
        """Record the first line of text after a submitted code. True if
        there was one. Called with the lock held."""
        for line in lines:
            if self._reply_from is None:
                return False
            text = line[self._reply_from:].strip()
            self._reply_from = 0
            if text:
                self._reply_from = None
                self.reply = text
                self.replies += 1
                return True
        return False

    def _watch(self):
        changed_at = None
        while True:
            code = self._process.poll()
            if code is not None:
                self._finish(code == 0 or changed_at is not None)
                return
            if (changed_at is None
                    and updater.stored_login_signature() != self._before):
                changed_at = time.monotonic()
            if changed_at is not None and (
                    time.monotonic() - changed_at > _EXIT_GRACE):
                # Signed in, and only a prompt meant for a terminal is left.
                self._kill()
                self._finish(True)
                return
            if (not self.started
                    and time.monotonic() - self._started_at > START_TIMEOUT):
                self._kill()
                self._finish(False)
                return
            time.sleep(_POLL)

    def _finish(self, succeeded):
        with self._lock:
            if self.finished:
                return
            self.finished = True
            self.succeeded = bool(succeeded) and not self.cancelled
        log(f"finished: succeeded={self.succeeded} cancelled={self.cancelled} "
             f"exit={self._process.poll()}")
        self._notify()

    def _kill(self):
        process = self._process
        if process is None or process.poll() is not None:
            return
        # The tree, not the process: the CLI may have children of its own.
        kill_tree(process.pid)

    def _notify(self):
        try:
            self._on_change()
        except Exception as exc:
            # Logged, never silent: the login carries on regardless.
            log(f"on_change failed: {type(exc).__name__}: {exc}")
