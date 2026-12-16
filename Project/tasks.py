"""The background tasks of one conversation, built from the CLI's task messages:
commands Claude runs in the background, subagents, monitors. No wx, so the
bookkeeping is testable on its own.

The CLI reports EVERY command Claude runs as a task, the ordinary ones that
finish inside the turn included, so a task is listed only once it is in the
background: started there (`is_backgrounded`), or moved there later by a patch,
which is what Send to background and the CLI's own auto-backgrounding raise.

A task ends with a `task_updated` whose status is terminal, a
`task_notification`, or both, in either order. Either one ends it, and the
second is ignored: a stopped task sometimes reports only the first.

Finished tasks are kept, never dropped after a while: a failed server is what
the user comes back to check.
"""

import time

from terminal_text import without_escapes


# The CLI's lifecycle words, both vocabularies, mapped to ours. task_updated
# says "killed" where task_notification says "stopped".
_ENDINGS = {
    "completed": "completed",
    "failed": "failed",
    "stopped": "stopped",
    "killed": "stopped",
}

RUNNING = "running"

# How an ended state is said: "finished" rather than "completed".
_ENDED_VERBS = {"completed": "finished", "failed": "failed", "stopped": "stopped"}

TASK_SUBTYPES = frozenset(
    {"task_started", "task_updated", "task_notification", "task_progress"})


def ended(subtype, data):
    """Whether a task message reports its task over."""
    data = data or {}
    if subtype == "task_updated":
        return (data.get("patch") or {}).get("status") in _ENDINGS
    return subtype == "task_notification" and data.get("status") in _ENDINGS


class Task:
    def __init__(self, task_id, description, task_type, background, started):
        self.id = task_id
        self.description = description or "A task"
        self.type = task_type or ""
        self.background = background
        self.state = RUNNING
        self.started = started
        self.ended = None
        # The CLI's closing sentence, which carries a command's exit code.
        self.summary = ""

    @property
    def running(self):
        return self.state == RUNNING

    @property
    def has_output(self):
        """Commands and monitors write output the CLI can read back;
        subagents report only through the conversation."""
        return "agent" not in self.type


class Change:
    """Something worth telling the user: a task reaching the background
    ("started") or a background task ending ("ended"). `moved`: it reached
    the background part way through, sent there by the user or by the CLI
    itself once a command runs long."""

    def __init__(self, kind, task, moved=False):
        self.kind = kind
        self.task = task
        self.moved = moved


class TaskBoard:
    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._tasks = {}

    def clear(self):
        self._tasks.clear()

    def apply(self, subtype, data):
        """One task message's raw payload. Returns the Change it makes, or
        None."""
        data = data or {}
        task_id = data.get("task_id")
        if not task_id:
            return None
        task = self._tasks.get(task_id)
        if subtype == "task_started":
            if task is not None:
                return None
            task = Task(task_id, data.get("description"), data.get("task_type"),
                        bool(data.get("is_backgrounded")), self._clock())
            self._tasks[task_id] = task
            return Change("started", task) if task.background else None
        if task is None:
            # Started before this board was listening: a resumed
            # conversation's CLI process is new, so none of its tasks lived.
            return None
        if subtype == "task_updated":
            patch = data.get("patch") or {}
            if patch.get("is_backgrounded") and not task.background and task.running:
                task.background = True
                change = Change("started", task, moved=True)
            else:
                change = None
            ending = self._end(task, patch.get("status"), "")
            return ending or change
        if subtype == "task_notification":
            return self._end(task, data.get("status"), data.get("summary"))
        return None

    def _end(self, task, status, summary):
        state = _ENDINGS.get(status or "")
        if state is None or not task.running:
            if summary and not task.running and not task.summary:
                task.summary = summary
            return None
        task.state = state
        task.ended = self._clock()
        task.summary = summary or ""
        return Change("ended", task) if task.background else None

    def end_turn(self):
        """A turn has ended. A foreground task cannot outlive its turn, so
        any still marked running missed its ending message."""
        for task_id in [t.id for t in self._tasks.values() if not t.background]:
            del self._tasks[task_id]

    def background(self):
        """Background tasks, running ones first, then newest first."""
        tasks = [t for t in self._tasks.values() if t.background]
        tasks.sort(key=lambda t: t.started, reverse=True)
        tasks.sort(key=lambda t: not t.running)
        return tasks

    def foreground_running(self):
        """True while a command or subagent holds up the turn, the case Send
        to background is for."""
        return any(t.running and not t.background for t in self._tasks.values())

    def get(self, task_id):
        return self._tasks.get(task_id)

    def describe(self, task):
        """One list row, read aloud: what it is, its name, how it stands."""
        now = self._clock()
        if task.running:
            state = "running for " + duration(now - task.started)
        else:
            took = duration((task.ended or now) - task.started)
            took = ("within a minute" if took == "under a minute"
                    else "after " + took)
            state = f"{_ENDED_VERBS[task.state]} {took}"
        return f"{kind_name(task)}: {task.description}, {state}"


def kind_name(task):
    if "agent" in task.type:
        return "Agent"
    if "monitor" in task.type:
        return "Monitor"
    if "bash" in task.type or "shell" in task.type:
        return "Command"
    return "Task"


def duration(seconds):
    """Spoken length of time, to the minute: a screen reader user hears
    "14 minutes" faster than a clock reading."""
    minutes = int(max(0, seconds) // 60)
    if minutes < 1:
        return "under a minute"
    hours, minutes = divmod(minutes, 60)
    parts = []
    if hours:
        parts.append(f"{hours} hour" + ("s" if hours != 1 else ""))
    if minutes:
        parts.append(f"{minutes} minute" + ("s" if minutes != 1 else ""))
    return " ".join(parts)


def plain_output(answer):
    """The text of a get_task_output answer as it would look in a terminal:
    colour codes removed, and a line a progress bar redrew with carriage
    returns reduced to what was left showing. A shortened output says so on
    its first line, the one read when the output opens."""
    text = without_escapes((answer or {}).get("output"))
    lines = [line.rstrip("\r").split("\r")[-1] for line in text.split("\n")]
    text = "\n".join(lines).strip("\n")
    if not text.strip():
        return "Nothing written yet."
    if (answer or {}).get("truncated"):
        total = (answer.get("total_bytes") or 0) // 1024
        return f"The last 8 KB of {total} KB, the end of the output.\n\n" + text
    return text


def announcement(change):
    """The sentence for a Change, spoken and written to the conversation."""
    task = change.task
    if change.moved:
        return f"Moved to the background: {task.description}."
    if change.kind == "started":
        return f"Background task started: {task.description}."
    return (f"Background task {_ENDED_VERBS[task.state]}: "
            f"{task.description}.")
