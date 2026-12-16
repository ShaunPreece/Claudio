"""The project search behind Attach a file (`Engine.suggest_files`) against the
real CLI, on this repository: how soon after ready it matches anything, and
what it answers for a word, a folder, a fuzzy fragment and a space. Asks
nothing of the model, so it costs nothing.

    .venv\\Scripts\\python.exe DevTools\\file_suggestions_check.py

Measured against Claude Code 2.1.310 on 28th October 2026: each answer took
under a tenth of a second. Straight after connecting, "attach" matched nothing
and two seconds later its three files; the empty query listed the top level at
once. Paths are relative with forward slashes, a folder ends in a separator,
at most 15 come back, a nested query matches only with forward slashes, and a
query with a space matches nothing.
"""

import concurrent.futures
import os
import time

import _engine_session as harness  # first: puts Project on the path
import engine_events as ev
from engine import ControlRequestFailed, Engine


ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))

events = harness.Events()


def ask(eng, query):
    started = time.monotonic()
    try:
        paths = eng.suggest_files(query).result(30)
    except concurrent.futures.TimeoutError:
        print(f"  {query!r}: no answer")
        return
    except ControlRequestFailed as exc:
        print(f"  {query!r}: refused: {exc}")
        return
    took = time.monotonic() - started
    print(f"  {query!r}: {len(paths)} in {took:.2f}s")
    for path in paths[:5]:
        print(f"      {path}")


def main():
    eng = Engine(events.on_event, permission_handler=None, cwd=ROOT,
                 model="haiku")
    eng.start()
    if not events.wait_for(lambda: events.since(0, ev.Ready), 90):
        print("The CLI never reported ready.")
        return
    print("Straight after ready, then each second")
    for _ in range(4):
        ask(eng, "attach")
        time.sleep(1)
    print("Once the index is built")
    for query in ("", "natv", "Project/ui/", "Project" + chr(92) + "ui" + chr(92),
                  "user guide", "zzzqqq"):
        ask(eng, query)
    eng.shutdown()


if __name__ == "__main__":
    main()
