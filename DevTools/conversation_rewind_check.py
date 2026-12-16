"""Rewinding the CONVERSATION against the real CLI, through the SDK's
resume_session_at: where the cut has to go, whether resume_drops_turn
accepts a cut that drops more than one turn, what is written to disk by the
resume alone, whether Claude has really forgotten the dropped turns, and
whether file rewinds still reach a prompt before the cut, both in place and
in a fork.

Measured against Claude Code 2.1.302 on 2nd November 2026: the cut is the
chosen prompt's parent, an assistant message; resume_drops_turn refused a cut
dropping two turns ("range contains a user entry not attributable to the
declared turn"); the resume alone wrote nothing, so the saved chain stayed
whole until the next prompt, which then became its only branch; Claude
answered NONE for the word from a dropped turn; file rewinds in place reached
both a prompt before the cut and a dropped one, and in a fork the one before
the cut; a fork's file was not written until its first prompt; and a cut on a
dropped branch was refused ("No message found"), since the CLI resumes the
newest branch.

Sends about eight short prompts to Haiku in %USERPROFILE%\\ClaudeSandbox, so
it costs a few cents. Writes and rewinds conversation_rewind_probe.txt there.

    .venv\\Scripts\\python.exe DevTools\\conversation_rewind_check.py
"""

import concurrent.futures
import dataclasses
import json
import os
import time

from claude_agent_sdk import get_session_messages
from claude_agent_sdk._internal.session_mutations import _find_session_file_with_dir

import _engine_session as harness  # first: puts Project on the path
import engine_events as ev
from engine import ControlRequestFailed, Engine


PROBE = os.path.join(harness.SANDBOX, "conversation_rewind_probe.txt")


def show(event):
    if isinstance(event, (ev.Prompt, ev.Error, ev.AssistantText)):
        print(f"  {event}")


events = harness.Events(show)


class CutEngine(Engine):
    """An Engine that resumes at a cut, with the options under test."""

    def __init__(self, *args, at=None, drops=None, fork=False, **kwargs):
        super().__init__(*args, **kwargs)
        self._cut = dict(resume_session_at=at, resume_drops_turn=drops,
                         fork_session=fork)

    def _build_options(self):
        return dataclasses.replace(super()._build_options(), **self._cut)


def start(resume=None, **cut):
    eng = CutEngine(events.on_event, harness.approve, cwd=harness.SANDBOX,
                    model="haiku", permission_mode="default", resume=resume,
                    **cut)
    mark = events.mark()
    eng.start()
    ok = events.wait_for(lambda: events.since(mark, ev.Ready)
                         or events.since(mark, ev.Error), 90)
    if not ok or events.since(mark, ev.Error):
        print(f"  START FAILED: {events.since(mark, ev.Error)}")
        eng.shutdown()
        return None
    return eng


def turn(eng, text):
    """The turn's prompt id, its replies and its session id."""
    mark = events.turn(eng, text)
    prompts = events.since(mark, ev.Prompt)
    replies = [e.text for e in events.since(mark, ev.AssistantText)]
    sid = next((e.data.get("session_id") for e in events.since(mark, ev.System)
                if e.subtype == "init"), None)
    return (prompts[0].uuid if prompts else None), replies, sid


def rewind(eng, uuid, dry_run):
    try:
        return eng.rewind_files(uuid, dry_run).result(30)
    except (ControlRequestFailed, concurrent.futures.TimeoutError) as exc:
        return f"failed: {exc!r}"


def probe():
    if not os.path.exists(PROBE):
        return "(no file)"
    with open(PROBE, encoding="utf-8") as f:
        return repr(f.read())


def entries(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def chain(session):
    return [(m.type, m.uuid[:8]) for m in
            get_session_messages(session, directory=harness.SANDBOX)]


def stop(eng):
    eng.shutdown()
    time.sleep(3)


def main():
    os.makedirs(harness.SANDBOX, exist_ok=True)
    if os.path.exists(PROBE):
        os.remove(PROBE)

    print("1. Three turns: a file, a word to remember, an edit")
    eng = start()
    if eng is None:
        return
    a, _r, session = turn(eng, "Use the Write tool to create "
                               "conversation_rewind_probe.txt containing exactly "
                               "the word one. Reply ok.")
    b, _r, _s = turn(eng, "Remember the word PELICAN for later. Reply ok.")
    c, _r, _s = turn(eng, "Use the Edit tool to change the word one to two in "
                          "conversation_rewind_probe.txt. Reply ok.")
    print(f"  session {session}; prompts a={a} b={b} c={c}; file {probe()}")
    stop(eng)

    path, project_dir = _find_session_file_with_dir(session, harness.SANDBOX)
    rows = entries(path)
    by_uuid = {e.get("uuid"): e for e in rows if e.get("uuid")}
    cut = by_uuid[b]["parentUuid"]
    print(f"  b's parent (the cut): {cut}, type {by_uuid.get(cut, {}).get('type')}")
    index = next(i for i, e in enumerate(rows) if e.get("uuid") == b)
    print("  entries just before b: "
          + ", ".join(f"{e.get('type')}/{e.get('subtype', '')}" for e in rows[index - 4:index]))
    print(f"  chain: {chain(session)}")
    files_before = set(os.listdir(project_dir))

    print("2. In place, dropping b and c, guarded by resume_drops_turn=b")
    eng = start(resume=session, at=cut, drops=b)
    if eng:
        print("  accepted at connect")
        stop(eng)
    print("3. In place, dropping b and c, unguarded")
    lines_before = len(entries(path))
    eng = start(resume=session, at=cut)
    if eng:
        print(f"  lines written by the resume alone: {len(entries(path)) - lines_before}")
        print(f"  chain before a new prompt: {chain(session)}")
        _d, replies, sid = turn(eng, "What word did I ask you to remember? If "
                                     "none, reply NONE.")
        print(f"  session after the prompt: {sid}; reply {replies}")
        print(f"  chain after it: {chain(session)}")
        print(f"  rewind to a (before the cut), dry run: {rewind(eng, a, True)}")
        print(f"  rewind to c (dropped), dry run: {rewind(eng, c, True)}")
        stop(eng)

    print("4. A fork at the same cut")
    eng = start(resume=session, at=cut, fork=True)
    if eng:
        new_files = set(os.listdir(project_dir)) - files_before
        print(f"  files written by the forked resume alone: {sorted(new_files)}")
        _e, replies, forked = turn(eng, "What word did I ask you to remember? "
                                        "If none, reply NONE.")
        print(f"  forked session {forked}; reply {replies}")
        print(f"  rewind to a, dry run: {rewind(eng, a, True)}")
        stop(eng)

    print("5. A cut on the branch step 3 dropped")
    eng = start(resume=session, at=by_uuid[c]["parentUuid"], drops=c, fork=True)
    if eng:
        print("  accepted")
        stop(eng)


if __name__ == "__main__":
    main()
