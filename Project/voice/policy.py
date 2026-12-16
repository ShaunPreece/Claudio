"""Which tool requests a voice conversation answers by itself, how the rest are
put into words, and what a spoken answer means. Pure functions, no wx.

Asking about every request sounds like broken recognition: a web search that
fetches five pages is five questions, and the user hears "it can't hear me say
yes". So whatever only reads is allowed without asking, and the question is
saved for what changes something.
"""

import os
import re

from chat.tools import mcp_words, words


# Tools that read and change nothing.
READ_ONLY_TOOLS = frozenset({
    "Read", "Grep", "Glob", "LS", "NotebookRead", "WebSearch", "WebFetch",
    "TodoWrite", "BashOutput", "ListMcpResourcesTool", "ReadMcpResourceTool",
})

# Tools that write one file, named in their input. Allowed inside the
# conversation's own folders.
EDIT_TOOLS = frozenset({"Write", "Edit", "MultiEdit", "NotebookEdit"})

# What a connector says about one of its tools. See `tool_labels`.
READS = "reads"
CHANGES = "changes"

# An MCP tool its connector does not label is allowed when its name holds a
# read verb and no write verb. Anything in neither list is asked about, so a
# missing write verb costs a question, never an unasked change.
READ_VERBS = frozenset({
    "get", "list", "search", "read", "find", "fetch", "query", "lookup",
    "view", "show", "describe", "count", "retrieve", "browse",
})
WRITE_VERBS = frozenset({
    "send", "create", "delete", "remove", "update", "edit", "write", "share",
    "post", "put", "patch", "move", "rename", "add", "set", "insert",
    "upload", "publish", "archive", "trash", "modify", "reply", "forward",
    "draft", "cancel", "accept", "decline", "invite", "mark", "label",
    "apply", "run", "execute", "start", "stop", "enable", "disable", "save",
    "copy", "import", "export", "submit", "approve", "assign", "close",
    "merge", "push", "revoke", "grant", "schedule", "book", "pay",
    "purchase", "order", "transfer", "sign", "download", "install",
})

# "Always" to one of these cannot mean "yes to this tool": that would allow
# every command, whatever it does. It moves the conversation to Auto instead,
# where Claude Code's own checker still stops a risky command. A rule for
# commands that start the same way does not help: the CLI asks about any
# compound command whatever its rules, and a command driving a device is
# nearly always compound (DevTools/permission_suggestions_check.py).
COMMANDS = frozenset({"Bash", "PowerShell"})

YES = "yes"
NO = "no"
ALWAYS = "always"

_YES_WORDS = frozenset({
    "yes", "yeah", "yep", "yup", "sure", "ok", "okay", "fine", "go",
    "do", "please", "approve", "approved", "allow", "absolutely",
    "definitely", "alright", "correct", "one", "1",
})
_NO_WORDS = frozenset({
    "no", "nope", "nah", "dont", "not", "stop", "cancel", "deny", "never",
    "wait", "two", "2",
})
# Longer than this, a yes is probably a yes with conditions attached, and
# going ahead would drop them.
_MAX_YES_WORDS = 4


def auto_allowed(tool_name, tool_input, edit_folders, label=None):
    """Why this request needs no question, or None if it does.

    `label` is the connector's own word on the tool (READS or CHANGES), which
    beats anything read into its name: "mark_read" holds a read verb."""
    if tool_name in READ_ONLY_TOOLS:
        return "reads only"
    if tool_name in EDIT_TOOLS:
        path = (tool_input or {}).get("file_path") or (tool_input or {}).get(
            "notebook_path")
        if path and _inside(path, edit_folders):
            return "inside the conversation's folder"
        return None
    if label == READS:
        return "labelled read-only by its connector"
    if label == CHANGES:
        return None
    mcp = mcp_words(tool_name)
    if mcp is not None:
        action = set(mcp[1])
        if action & READ_VERBS and not action & WRITE_VERBS:
            return "a read-only connector tool"
    return None


def tool_labels(status):
    """READS or CHANGES for each connector tool, by full name, from the CLI's
    MCP status (`Engine.mcp_status`).

    THE CLI PASSES ON ONLY THE HINTS THAT ARE TRUE, so an unlabelled tool on a
    server that labels its others is one that changes things, while a server
    that labels nothing has said nothing. Its tools are left out, to be judged
    by name.
    """
    labels = {}
    for server in (status or {}).get("mcpServers") or []:
        tools = server.get("tools") or []
        if not any(tool.get("annotations") for tool in tools):
            continue
        prefix = f"mcp__{_mcp_name(server.get('name', ''))}__"
        for tool in tools:
            notes = tool.get("annotations") or {}
            reads = notes.get("readOnly") and not notes.get("destructive")
            labels[prefix + _mcp_name(tool.get("name", ""))] = (
                READS if reads else CHANGES)
    return labels


def question(tool_name, tool_input):
    """The request as one spoken sentence, ending with the question."""
    return f"{_describe(tool_name, tool_input or {})} Shall I go ahead?"


def parse_answer(text):
    """YES, ALWAYS or NO for something the user said back.

    Anything that is not plainly yes counts as no, and its words go back to
    Claude, so "no, put it on the desktop instead" or an instruction with no
    "no" in it at all is acted on rather than lost. A misheard yes therefore
    costs a repeat, never an unwanted change.
    """
    said = words(text.lower().replace("'", ""))
    if not said:
        return NO
    refused = any(word in _NO_WORDS for word in said) or "but" in said
    # "Don't ask again" holds a no word, and "no, always ask" an always.
    if said[0] in _YES_WORDS and "ask again" in " ".join(said):
        return ALWAYS
    if ("always" in said and not refused) or said in (["three"], ["3"]):
        return ALWAYS
    if refused:
        return NO
    if said[0] in _YES_WORDS and len(said) <= _MAX_YES_WORDS:
        return YES
    return NO


def denial(text):
    """The message Claude gets for a spoken no."""
    said = text.strip()
    if not said:
        return "The user said no."
    return f'The user said no, in these words: "{said}"'


# ---- helpers -----------------------------------------------------------------

def _describe(tool_name, ti):
    if tool_name in COMMANDS:
        purpose = (ti.get("description") or "").strip().rstrip(".")
        if purpose:
            return f"I'd like to run a command to {_lower_first(purpose)}."
        return "I'd like to run a command."
    if tool_name == "Write":
        path = ti.get("file_path", "")
        verb = "replace" if path and os.path.exists(path) else "create"
        return f"I'd like to {verb} the file {os.path.basename(path)}."
    if tool_name in EDIT_TOOLS:
        path = ti.get("file_path") or ti.get("notebook_path") or ""
        return f"I'd like to change the file {os.path.basename(path)}."
    if tool_name == "ExitPlanMode":
        return "My plan is ready, and I'd like to start work on it."
    mcp = mcp_words(tool_name)
    if mcp is not None:
        server, action = mcp
        return f"I'd like to use {' '.join(server)} to {' '.join(action)}."
    return f"I'd like to use the {tool_name} tool."


def _mcp_name(name):
    """A server or tool name as the CLI writes it into a tool's full name:
    "claude.ai Gmail" becomes "claude_ai_Gmail"."""
    return re.sub(r"[^A-Za-z0-9_-]", "_", name)


def _inside(path, folders):
    # realpath, so "..\" and junctions cannot step out of an allowed folder. A
    # relative path has no folder to be inside, so it is asked about.
    if not os.path.isabs(path):
        return False
    target = os.path.normcase(os.path.realpath(path))
    for folder in folders:
        root = os.path.normcase(os.path.realpath(folder))
        try:
            if os.path.commonpath([target, root]) == root:
                return True
        except ValueError:
            continue  # different drives
    return False


def _lower_first(text):
    return text[:1].lower() + text[1:]
