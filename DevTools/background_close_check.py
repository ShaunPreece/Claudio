"""Whether a background command outlives the CLI process that started it. Runs
two pings against the real CLI, each with its own count so its process can be
found by command line:

  1. stopped with stop_task, then looked for;
  2. left running through Engine.shutdown(), waited for, then looked for.

Any ping still alive at the end is killed. Sends two short prompts to Haiku
in %USERPROFILE%\\ClaudeSandbox, so it costs a few cents.

    .venv\\Scripts\\python.exe DevTools\\background_close_check.py

Measured against Claude Code 2.1.310 on 28th October 2026: stop_task ends the
ping, while the CLI exiting leaves it running under an orphaned shell. Both
end once Engine.shutdown stops the live tasks before disconnecting.
"""

import os
import subprocess
import time

import _engine_session as harness  # first: puts Project on the path
import engine
import engine_events as ev
import tasks
from engine import Engine


def prompt(count):
    return ("Use the Bash tool with run_in_background set to true to run "
            f"exactly this command: ping -n {count} 127.0.0.1\nThen reply "
            "with the single word started. Do not check on it.")


def pings():
    """{pid: count} of every ping.exe running."""
    out = subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         "Get-CimInstance Win32_Process -Filter \"Name='PING.EXE'\" | "
         "ForEach-Object { \"$($_.ProcessId) $($_.CommandLine)\" }"],
        capture_output=True, text=True, timeout=30).stdout
    found = {}
    for line in out.splitlines():
        parts = line.split()
        if "-n" in parts:
            found[int(parts[0])] = int(parts[parts.index("-n") + 1])
    return found


def alive(count):
    return count in pings().values()


class Session:
    def __init__(self):
        self.board = tasks.TaskBoard()
        self.events = harness.Events(self._track)
        self.engine = Engine(self.events.on_event, harness.approve,
                             cwd=harness.SANDBOX, model="haiku",
                             permission_mode="default")
        self._closed = False

    def close(self):
        """Shut the engine down, once however often this is called, since
        `Engine.shutdown` is safe to call only once."""
        if not self._closed:
            self._closed = True
            self.engine.shutdown()

    def _track(self, event):
        if isinstance(event, ev.Task):
            self.board.apply(event.subtype, event.data)

    def start_ping(self, count):
        self.engine.start()
        assert self.events.wait_for(
            lambda: self.events.since(0, ev.Ready), 90), "no ready"
        self.engine.send(prompt(count))
        assert self.events.wait_for(self.board.background, 90), \
            "no background task"
        deadline = time.monotonic() + 20
        while not alive(count) and time.monotonic() < deadline:
            time.sleep(1)
        assert alive(count), f"ping -n {count} never appeared"
        return self.board.background()[0]


def report(label, count, seconds=10):
    deadline = time.monotonic() + seconds
    while alive(count) and time.monotonic() < deadline:
        time.sleep(1)
    print(f"{label}: ping -n {count} "
          + ("STILL RUNNING" if alive(count) else "ended"))


def main():
    os.makedirs(harness.SANDBOX, exist_ok=True)
    sessions = []
    try:
        s = Session()
        sessions.append(s)
        task = s.start_ping(171)
        s.engine.stop_task(task.id)
        report("1. stop_task", 171)
        s.close()
        s.engine._thread.join(20)

        s = Session()
        sessions.append(s)
        s.start_ping(172)
        s.close()
        engine.wait_for_shutdowns()
        report("2. shutdown, waited for", 172, seconds=15)
    finally:
        # A failed step leaves its engine running and its ping alive under an
        # orphaned shell, the leak this check measures.
        for s in sessions:
            s.close()
        engine.wait_for_shutdowns()
        for pid, count in pings().items():
            if count in (171, 172):
                subprocess.run(["taskkill", "/F", "/PID", str(pid)],
                               capture_output=True)


if __name__ == "__main__":
    main()
