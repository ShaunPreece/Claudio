"""Helpers for the session-resume feature: listing prior sessions and turning a
saved session's messages into simple (speaker, text) lines the main window can
show in the conversation box.

These wrap the Claude Agent SDK session functions. list_sessions and
get_session_messages are synchronous and read files, so callers should run them
off the GUI thread for large sessions.
"""

import re
from datetime import datetime

from claude_agent_sdk import get_session_messages, list_sessions

from chat.tools import describe as describe_tool
from rewind import COMMAND_TOOLS
from spoken import spoken_date
from voice import prompt as voice_prompt


# How the CLI stores a typed slash command. Its output is stored as a system
# entry, which get_session_messages does not return.
_COMMAND = re.compile(
    r"<command-name>(.*?)</command-name>.*?<command-args>(.*?)</command-args>",
    re.S)


def _user_text(text):
    """A user message's text as the user typed it."""
    command = _COMMAND.search(text)
    if command:
        return f"{command[1].strip()} {command[2].strip()}".strip()
    return voice_prompt.strip(text)


def list_recent_sessions(directory, limit=50):
    """Return SDKSessionInfo objects for a folder, newest first.

    NO GIT WORKTREES, and that is what makes this fast. With them the SDK
    runs `git worktree list` and waits up to five seconds for it; started from
    the installed app git does not answer, so each Continue and Resume would
    sit out the timeout on the GUI thread, and a screen reader waiting on a
    window that cannot answer passes on no keys, freezing the whole PC under
    NVDA and Narrator alike. Claudio never opens a worktree, so nothing is
    lost.
    """
    return list_sessions(directory=directory, limit=limit,
                         include_worktrees=False)


def format_session_label(info):
    """A one-line, screen-reader friendly label for a session."""
    try:
        stamp = datetime.fromtimestamp(info.last_modified / 1000)
        when = f"{spoken_date(stamp)}, {stamp:%H:%M}"
    except (ValueError, OverflowError, OSError):
        when = "unknown time"
    title = (
        info.custom_title
        or info.summary
        or info.first_prompt
        or "(untitled conversation)"
    )
    title = title.strip().replace("\n", " ")
    if len(title) > 80:
        title = title[:80] + "..."
    return f"{when}  -  {title}"


def stringify_tool_result(content, is_error=False):
    """Flatten a tool result's content to text, capped at 4000 characters so
    long output cannot flood the conversation."""
    if content is None:
        return ""
    if isinstance(content, str):
        text = content
    elif isinstance(content, list):
        parts = []
        for item in content:
            if isinstance(item, dict):
                parts.append(item.get("text") or item.get("content") or "")
            else:
                parts.append(str(item))
        text = "\n".join(p for p in parts if p)
    else:
        text = str(content)
    if is_error:
        text = "(error) " + text
    if len(text) > 4000:
        text = text[:4000] + "\n... (output truncated)"
    return text.strip()


def format_session_messages(messages):
    """Turn a list of SessionMessage into (speaker, text) pairs for display."""
    out = []
    for m in messages:
        msg = getattr(m, "message", None)
        if not isinstance(msg, dict):
            continue
        role = msg.get("role")
        content = msg.get("content")

        if isinstance(content, str):
            if role == "user":
                content = _user_text(content)
            if content.strip():
                speaker = "You" if role == "user" else "Claude"
                out.append((speaker, content.strip()))
            continue

        if isinstance(content, list):
            for block in content:
                if not isinstance(block, dict):
                    continue
                btype = block.get("type")
                if btype == "text":
                    text = block.get("text", "")
                    if role == "user":
                        text = _user_text(text)
                    if text.strip():
                        speaker = "Claude" if role == "assistant" else "You"
                        out.append((speaker, text.strip()))
                elif btype == "thinking":
                    text = block.get("thinking", "")
                    if text.strip():
                        out.append(("Claude (thinking)", text.strip()))
                elif btype == "tool_use":
                    out.append(("Claude (tool)", describe_tool(
                        block.get("name"), block.get("input"))))
                elif btype == "tool_result":
                    text = stringify_tool_result(
                        block.get("content"), block.get("is_error", False)
                    )
                    if text:
                        out.append(("Tool result", text))
    return out


def last_todo_write(messages):
    """The list in the conversation's latest TodoWrite call, or None. A
    rewound conversation's saved history ends at the rewind, so this is the
    list as it stood there."""
    todos = None
    for m in messages:
        msg = getattr(m, "message", None)
        if not isinstance(msg, dict) or msg.get("role") != "assistant":
            continue
        content = msg.get("content")
        for block in content if isinstance(content, list) else ():
            if (isinstance(block, dict) and block.get("type") == "tool_use"
                    and block.get("name") == "TodoWrite"):
                todos = (block.get("input") or {}).get("todos")
    return todos


def prompt_points(messages):
    """Every user message that is text alone, as (uuid, text, commands),
    oldest first: the points a file rewind can go back to, and whether Claude
    ran a shell command before the next of them (`rewind.COMMAND_TOOLS`).
    Tool results are user messages too, and are left out;
    `rewind.Checkpoints` drops what the CLI wrote."""
    out = []
    for m in messages:
        msg = getattr(m, "message", None)
        if not isinstance(msg, dict):
            continue
        content = msg.get("content")
        if getattr(m, "type", None) == "assistant":
            if out and isinstance(content, list) and any(
                    isinstance(b, dict) and b.get("type") == "tool_use"
                    and b.get("name") in COMMAND_TOOLS for b in content):
                out[-1] = (*out[-1][:2], True)
            continue
        if getattr(m, "type", None) != "user":
            continue
        if isinstance(content, list):
            if not content or any(not isinstance(b, dict) or b.get("type") != "text"
                                  for b in content):
                continue
            content = "\n\n".join(b.get("text", "") for b in content)
        if isinstance(content, str) and m.uuid:
            out.append((m.uuid, content, False))
    return out


def before(messages, uuid):
    """The messages ahead of the one with `uuid`, or None when it is not in
    them. The last of them is where a conversation rewind cuts, as
    `Engine(resume_at=...)`."""
    for i, m in enumerate(messages):
        if m.uuid == uuid:
            return messages[:i]
    return None


def load_history(session_id, directory, messages=None):
    """Fetch a session's messages. Returns its (speaker, text) lines and its
    prompt_points. `messages`, when given, have been read already."""
    if messages is None:
        messages = get_session_messages(session_id, directory=directory)
    return format_session_messages(messages), prompt_points(messages)
