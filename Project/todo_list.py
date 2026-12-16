"""Claude's to-do list for the conversation, as text to read. No wx.

The CLI keeps the list one JSON file per task in `tasks\\<session id>\\` under
its configuration folder, written by the TaskCreate and TaskUpdate tools
(`{"id", "subject", "description", "status", ...}`). An older CLI, or a model
the CLI still gives the older tool, keeps it as the whole list in each
TodoWrite call instead (`{"content", "status", "activeForm"}`), which the
engine holds on to. The task files are measured against Claude Code 2.1.317
with DevTools/todo_list_probe.py; the TodoWrite shape is its documented input.
"""

import json
import os

from paths import claude_config_dir


_STATUS_WORDS = {
    "completed": "Done",
    "in_progress": "In progress",
    "pending": "To do",
}


def read_tasks(session_id, root=None):
    """The session's tasks as (subject, status), in the order they were made.
    Empty when the session has none. A file that cannot be read is skipped:
    the CLI may be rewriting it."""
    if not session_id:
        return []
    folder = os.path.join(root or claude_config_dir(), "tasks", session_id)
    try:
        names = os.listdir(folder)
    except OSError:
        return []
    found = []
    for name in names:
        if not name.endswith(".json"):
            continue
        try:
            with open(os.path.join(folder, name), encoding="utf-8") as f:
                task = json.load(f)
        except (OSError, ValueError):
            continue
        if not isinstance(task, dict) or task.get("status") not in _STATUS_WORDS:
            continue
        found.append((_order(task.get("id"), name),
                      str(task.get("subject") or "").strip(), task["status"]))
    return [(subject, status) for _key, subject, status in sorted(found)]


def from_todo_write(todos):
    """A TodoWrite call's list as (subject, status)."""
    if not isinstance(todos, list):
        return []
    return [(str(t.get("content") or "").strip(), t.get("status"))
            for t in todos
            if isinstance(t, dict) and t.get("status") in _STATUS_WORDS]


def describe(items):
    """The list as text: a summary line first, which is what the screen
    reader announces, then one numbered line per task."""
    if not items:
        return ("Claude has no to-do list in this conversation. It makes one "
                "for a longer job with several steps.")
    done = sum(1 for _subject, status in items if status == "completed")
    working = [subject for subject, status in items if status == "in_progress"]
    summary = f"{done} of {len(items)} done."
    if working:
        summary += f" Working on: {'; '.join(working)}."
    lines = [f"{number}. {_STATUS_WORDS[status]}: {subject or '(no title)'}"
             for number, (subject, status) in enumerate(items, 1)]
    return "\n".join([summary, ""] + lines)


def _order(task_id, name):
    """Numeric ids sort as numbers, so task 10 comes after task 9."""
    text = str(task_id if task_id is not None else name.rsplit(".", 1)[0])
    # isdecimal, not isdigit: "²" is a digit that int() refuses.
    return (0, int(text), "") if text.isdecimal() else (1, 0, text)
