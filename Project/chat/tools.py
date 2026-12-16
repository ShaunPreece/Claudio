"""A tool request as one line of the conversation: what Claude is doing, with
the command, file or search it names, rather than the bare tool name.

Pure functions, no wx. Used for live requests and for a resumed conversation,
so both read the same.
"""

import ntpath
import re


# A line longer than this is cut at a word: a command can run to pages, and the
# line is for following along, not for reading the command back.
LINE_LIMIT = 150

# Tools that name one file, by the input field that holds it, and the verb
# shown with it.
_FILE_TOOLS = {
    "Read": ("Reading", "file_path"),
    "NotebookRead": ("Reading", "notebook_path"),
    "Edit": ("Editing", "file_path"),
    "MultiEdit": ("Editing", "file_path"),
    "NotebookEdit": ("Editing", "notebook_path"),
}

_COMMAND_TOOLS = frozenset({"Bash", "PowerShell"})

# TaskUpdate's status, as the verb for its line.
_TASK_STATUS_VERBS = {
    "in_progress": "Starting",
    "completed": "Finishing",
    "deleted": "Removing",
}


def describe(name, tool_input):
    """One line for a tool request: "Running: git status", "Editing
    engine.py", "Hydra: search mail"."""
    ti = tool_input if isinstance(tool_input, dict) else {}
    return _cut(_describe(name or "a tool", ti))


def _describe(name, ti):
    if name in _COMMAND_TOOLS:
        command = _first_line(ti.get("command"))
        return f"Running: {command}" if command else "Running a command"
    if name in _FILE_TOOLS:
        verb, field = _FILE_TOOLS[name]
        return _with_file(verb, ti.get(field))
    if name == "Write":
        return _with_file("Writing", ti.get("file_path"))
    if name == "Grep":
        pattern = _text(ti.get("pattern"))
        where = _base(ti.get("path"))
        found = f"Searching for {pattern}" if pattern else "Searching files"
        return f"{found} in {where}" if where else found
    if name == "Glob":
        pattern = _text(ti.get("pattern"))
        return f"Finding files: {pattern}" if pattern else "Finding files"
    if name == "WebSearch":
        query = _text(ti.get("query"))
        return f"Searching the web for {query}" if query else "Searching the web"
    if name == "WebFetch":
        url = _text(ti.get("url"))
        return f"Fetching {url}" if url else "Fetching a web page"
    if name in ("Task", "Agent"):
        what = _text(ti.get("description"))
        return f"Starting an agent: {what}" if what else "Starting an agent"
    if name == "TodoWrite":
        return "Updating the to-do list"
    if name == "TaskCreate":
        subject = _text(ti.get("subject"))
        return (f"Adding to the to-do list: {subject}" if subject
                else "Adding to the to-do list")
    if name == "TaskUpdate":
        task = _text(str(ti.get("taskId") or ""))
        verb = _TASK_STATUS_VERBS.get(ti.get("status"), "Updating")
        return f"{verb} task {task}" if task else f"{verb} a task"
    if name in ("TaskList", "TaskGet"):
        return "Reading the to-do list"
    if name == "TaskStop":
        return "Stopping a background task"
    if name == "ExitPlanMode":
        return "Presenting the plan"
    if name == "ToolSearch":
        return "Loading tools"
    mcp = mcp_words(name)
    if mcp:
        server, action = mcp
        return f"{' '.join(server).capitalize()}: {' '.join(action)}"
    return f"Using {name}"


def mcp_words(name):
    """(server words, action words) for an MCP tool's full name,
    mcp__server__action, or None for any other tool. A claude.ai connector's
    prefix is dropped: "mcp__claude_ai_Gmail__search_threads" gives
    (["gmail"], ["search", "threads"])."""
    parts = name.split("__", 2)
    if len(parts) != 3 or parts[0] != "mcp":
        return None
    return words(parts[1].removeprefix("claude_ai_")), words(parts[2])


def _with_file(verb, path):
    base = _base(path)
    return f"{verb} {base}" if base else f"{verb} a file"


def _base(path):
    # ntpath splits on both separators, so a POSIX path from WSL or a Git Bash
    # command is named by its file too.
    text = _text(path).rstrip("\\/")
    return ntpath.basename(text) or text


def _first_line(value):
    lines = [line.strip() for line in _text(value).splitlines() if line.strip()]
    if not lines:
        return ""
    return lines[0] + (" ..." if len(lines) > 1 else "")


def _text(value):
    return value.strip() if isinstance(value, str) else ""


def words(name):
    """Lower-case words from snake_case, kebab-case, camelCase or a
    sentence."""
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name)
    return [w for w in re.split(r"[^A-Za-z0-9]+", spaced.lower()) if w]


def _cut(line):
    if len(line) <= LINE_LIMIT:
        return line
    cut = line.rfind(" ", 0, LINE_LIMIT)
    return line[:cut if cut > 0 else LINE_LIMIT] + " ..."
