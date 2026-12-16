"""The engine's three background-task actions against the real CLI: reading a
running command's output (get_task_output), stopping it (stop_task), and
moving a command the turn is waiting on into the background
(background_tasks). Prints every task event and every answer.

Sends two short prompts to Haiku in %USERPROFILE%\\ClaudeSandbox, each asking
for one ping command, so it costs a few cents.

    .venv\\Scripts\\python.exe DevTools\\background_tasks_check.py

Measured against Claude Code 2.1.310 on 28th October 2026: get_task_output
answered a running command's output; stop_task ended it with a "killed"
patch followed by a "stopped" notification; background_tasks answered {} and
the waiting command reported an is_backgrounded patch, after which the turn
ended while the command ran on.
"""

import os
import time

import _engine_session as harness  # first: puts Project on the path
import engine_events as ev
import tasks
from engine import ControlRequestFailed, Engine


BACKGROUND_PROMPT = (
    "Use the Bash tool with run_in_background set to true to run exactly this "
    "command: ping -n 60 127.0.0.1\nThen reply with the single word started. "
    "Do not check on it.")
FOREGROUND_PROMPT = (
    "Use the Bash tool, NOT in the background, to run exactly this command: "
    "ping -n 40 127.0.0.1\nWait for it, then reply with the single word done.")

board = tasks.TaskBoard()


def show(event):
    if isinstance(event, ev.Task):
        change = board.apply(event.subtype, event.data)
        data = event.data
        print(f"  task {event.subtype}: {data.get('task_id')} "
              f"bg={data.get('is_backgrounded')} patch={data.get('patch')} "
              f"status={data.get('status')}"
              + (f"  -> {tasks.announcement(change)}" if change else ""))
    elif isinstance(event, (ev.AssistantText, ev.Error, ev.Busy, ev.Ready)):
        print(f"  {event}")


events = harness.Events(show)


def action(name, future):
    """Print the engine's answer to one task request."""
    try:
        answer, error = future.result(20), None
    except (ControlRequestFailed, TimeoutError) as exc:
        answer, error = None, exc
    if isinstance(answer, dict) and "output" in answer:
        answer = dict(answer, output=answer["output"][-200:])
    print(f"  action {name}: error={error} answer={answer}")


def main():
    os.makedirs(harness.SANDBOX, exist_ok=True)
    eng = Engine(events.on_event, harness.approve, cwd=harness.SANDBOX,
                 model="haiku", permission_mode="default")
    eng.start()
    assert events.wait_for(lambda: events.since(0, ev.Ready), 90), "no ready"

    print("1. A command started in the background")
    eng.send(BACKGROUND_PROMPT)
    assert events.wait_for(lambda: board.background(), 90), "no background task"
    task = board.background()[0]
    time.sleep(4)
    action("output", eng.task_output(task.id))
    action("stop", eng.stop_task(task.id))
    events.wait_for(lambda: not board.get(task.id).running, 20)
    print(f"  row now: {board.describe(board.get(task.id))}")
    events.wait_for(lambda: not eng.is_busy(), 90)

    print("2. A foreground command sent to the background")
    eng.send(FOREGROUND_PROMPT)
    assert events.wait_for(board.foreground_running, 90), "no foreground task"
    time.sleep(3)
    action("background", eng.background_foreground_tasks())
    events.wait_for(lambda: board.background() and len(board.background()) > 1, 20)
    for t in board.background():
        print(f"  row: {board.describe(t)}")
    events.wait_for(lambda: not eng.is_busy(), 90)
    for t in board.background():
        if t.running:
            eng.stop_task(t.id)
    time.sleep(3)
    eng.shutdown()


if __name__ == "__main__":
    main()
