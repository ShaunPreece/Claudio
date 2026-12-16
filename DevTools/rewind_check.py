"""File rewinds against the real CLI: which prompt ids the engine reports, what
a dry run says, whether a real rewind restores the file, and whether a
RESUMED conversation can still rewind to a prompt sent before the resume.

Sends three short prompts to Haiku in %USERPROFILE%\\ClaudeSandbox, so it
costs a few cents. Writes and rewinds rewind_probe.txt there.

    .venv\\Scripts\\python.exe DevTools\\rewind_check.py

Measured against Claude Code 2.1.310 on 28th October 2026: each prompt's
echo carried the uuid the saved history later gave it; the dry run listed the
file with insertions and deletions counted from the rewind's side (undoing a
one-line file Claude created: 0 and 1) and changed nothing; the real rewind
restored the file and answered only canRewind and skippedLinks; and a resumed
session rewound to a prompt sent before the resume, deleting the file Claude
had created.
"""

import concurrent.futures
import os
import time

import _engine_session as harness  # first: puts Project on the path
import engine_events as ev
from engine import ControlRequestFailed, Engine


PROBE = os.path.join(harness.SANDBOX, "rewind_probe.txt")


def show(event):
    if isinstance(event, (ev.Prompt, ev.Error, ev.AssistantText)):
        print(f"  {event}")


events = harness.Events(show)


def turn(eng, text):
    """The prompt id the turn's echo carried."""
    prompts = events.since(events.turn(eng, text), ev.Prompt)
    return prompts[0].uuid if prompts else None


def rewind(eng, uuid, dry_run):
    try:
        answer = eng.rewind_files(uuid, dry_run).result(30)
    except (ControlRequestFailed, concurrent.futures.TimeoutError) as exc:
        answer = f"failed: {exc!r}"
    print(f"  rewind{' (dry run)' if dry_run else ''}: {answer}")


def probe():
    if not os.path.exists(PROBE):
        return "(no file)"
    with open(PROBE, encoding="utf-8") as f:
        return repr(f.read())


def start(resume=None):
    eng = Engine(events.on_event, harness.approve, cwd=harness.SANDBOX,
                 model="haiku", permission_mode="default", resume=resume)
    mark = events.mark()
    eng.start()
    assert events.wait_for(lambda: events.since(mark, ev.Ready), 90), "no ready"
    return eng


def main():
    os.makedirs(harness.SANDBOX, exist_ok=True)
    if os.path.exists(PROBE):
        os.remove(PROBE)
    eng = start()

    print("1. Two edits")
    first = turn(eng, "Use the Write tool to create rewind_probe.txt containing "
                      "exactly the word one. Reply ok.")
    print(f"  file: {probe()}")
    second = turn(eng, "Use the Edit tool to change the word one to two in "
                       "rewind_probe.txt. Reply ok.")
    print(f"  file: {probe()}")
    session = next((e.data.get("session_id") for e in events.since(0, ev.System)
                    if e.subtype == "init"), None)

    print("2. Rewind to the second prompt: dry run, then for real")
    rewind(eng, second, True)
    print(f"  file after dry run: {probe()}")
    rewind(eng, second, False)
    print(f"  file after rewind: {probe()}")
    eng.shutdown()
    time.sleep(2)

    print("3. Resumed: rewind to the first prompt, sent before the resume")
    eng = start(resume=session)
    rewind(eng, first, True)
    rewind(eng, first, False)
    print(f"  file after rewind: {probe()}")
    print("4. A prompt after the resume, then rewind to it")
    third = turn(eng, "Use the Write tool to create rewind_probe.txt containing "
                      "exactly the word three. Reply ok.")
    print(f"  file: {probe()}")
    rewind(eng, third, False)
    print(f"  file after rewind: {probe()}")
    eng.shutdown()


if __name__ == "__main__":
    main()
