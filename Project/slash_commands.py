"""The slash commands the Commands dialog lists (ui/commands_dialog.py), and the
words it says about them. No wx.

Two sources. The CLI lists what an SDK session can type in its initialize
response (`get_server_info()["commands"]`: name, description, argumentHint,
aliases, builtin); skills and plugins are listed there too. Terminal commands
it does NOT list, such as /rewind and /resume, cannot be typed into an SDK
session, so the ones Claudio does from a menu are added here, and choosing one
runs that menu item instead.

`builtin` is true for Claude Code's bundled skills (/simplify, /loop) as well
as its commands, so it says where a command comes from, not what kind it is.
Shapes from DevTools/slash_commands_probe.py.
"""

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Command:
    name: str                 # without the slash
    description: str
    hint: str = ""            # what may be typed after it, in the CLI's notation
    aliases: tuple = ()
    builtin: bool = False
    # Set for a command Claudio does itself: the menu item it runs, named for
    # the frame to map, and where that item is.
    action: str = ""
    where: str = ""


# Terminal commands the CLI does not offer an SDK session, which Claudio does
# from a menu.
CLAUDIO_COMMANDS = (
    Command("rewind", "Go back to before one of your messages: the "
            "conversation, Claude's file changes, or both.",
            action="rewind", where="Sessions menu, Rewind, Ctrl+Shift+Z"),
    Command("resume", "Choose a previous conversation in this folder to carry "
            "on.", action="resume",
            where="Sessions menu, Resume a conversation"),
    Command("tasks", "List the commands and agents Claude has running in the "
            "background, read their output or stop one.", action="tasks",
            where="Sessions menu, Background tasks, Ctrl+Shift+T"),
    Command("todos", "Claude's to-do list for the job it is doing, and how far "
            "through it is.", action="todos",
            where="Sessions menu, To-do list, Ctrl+Shift+D"),
    Command("remote-control", "Let the Claude phone app or claude.ai/code "
            "carry on this conversation, or stop it.", aliases=("rc",),
            action="remote_control",
            where="Sessions menu, Remote Control this conversation, "
                  "Ctrl+Shift+R"),
    Command("login", "Sign in, or change to a different Claude account.",
            action="login", where="Claude menu, Account and usage, Log in or "
                  "change account"),
    Command("status", "The signed-in Claude account, plan and organisation.",
            action="account", where="Claude menu, Account and usage, Account info"),
    Command("permissions", "List the rules that let Claude use a tool "
            "without asking, always ask, or never allow it, and where each "
            "comes from.", aliases=("allowed-tools",), action="permissions",
            where="Claude menu, Permission rules"),
)

# Listed commands Claudio also has a menu item for. Typing them still works;
# the note says where the menu item is.
ALSO_IN_MENUS = {
    "clear": "Sessions menu, New conversation, Ctrl+N",
    "model": "Claude menu, Model",
    "effort": "Claude menu, Effort",
    "mcp": "Claude menu, MCP servers, Ctrl+Shift+M",
    "usage": "Claude menu, Account and usage, Usage details",
    "context": "Claude menu, Account and usage, Context details",
}

# Listed, but only for sessions a server launches.
_NOT_FOR_US = {"workflow-launch-exec"}

# What the CLI's descriptions use that a screen reader reads badly or skips.
_DASH = re.compile("\\s*\u2014\\s*")
_SPOKEN = str.maketrans({"\u2013": "-", "\u2192": "to", "\u2026": "..."})


def parse(entries):
    """The CLI's command entries as Commands, without the ones no Claudio
    user can run: internal names, and those whose description says they
    are removed or renamed."""
    commands = []
    for raw in entries or ():
        if not isinstance(raw, dict):
            continue
        name = str(raw.get("name") or "").strip().lstrip("/")
        description = _spoken(raw.get("description"))
        if (not name or name.startswith("__") or name in _NOT_FOR_US
                or description.startswith(("(removed)", "Renamed to "))):
            continue
        commands.append(Command(
            name=name,
            description=description,
            hint=_spoken(raw.get("argumentHint")),
            aliases=tuple(str(a) for a in raw.get("aliases") or ()),
            builtin=raw.get("builtin") is True,
        ))
    return commands


def all_commands(cli_entries):
    """The CLI's commands with Claudio's own, in name order. A CLI command
    wins over Claudio's of the same name, should it start listing one."""
    cli = parse(cli_entries)
    listed = {c.name for c in cli}
    merged = cli + [c for c in CLAUDIO_COMMANDS if c.name not in listed]
    return sorted(merged, key=lambda c: c.name.lower())


def matching(commands, query):
    """The commands whose name, alias or description holds `query`, names
    starting with it first, then names holding it, then the rest, each in
    name order. Every command for an empty query."""
    query = query.strip().lstrip("/").lower()
    if not query:
        return list(commands)
    ranked = []
    for command in commands:
        names = [command.name.lower()] + [a.lower() for a in command.aliases]
        if any(n.startswith(query) for n in names):
            rank = 0
        elif any(query in n for n in names):
            rank = 1
        elif query in command.description.lower():
            rank = 2
        else:
            continue
        ranked.append((rank, command))
    return [c for _rank, c in sorted(ranked, key=lambda rc: rc[0])]


def row(command):
    """The list's line: the name, so first-letter navigation finds it, and
    the description's first sentence."""
    return f"{command.name}: {first_sentence(command.description)}"


def first_sentence(text, limit=120):
    text = " ".join(text.split())
    end = text.find(". ")
    if end != -1:
        text = text[:end + 1]
    if len(text) > limit:
        text = text[:limit].rsplit(" ", 1)[0] + "..."
    return text


def details(command):
    """Everything about one command, for the dialog's details box."""
    lines = [f"/{command.name} {command.hint}".rstrip(), command.description]
    if command.action:
        lines.append(f"Claudio does this from the {command.where}. "
                     "Use opens it.")
        return "\n\n".join(lines)
    if command.aliases:
        also = ", ".join("/" + a for a in command.aliases)
        lines.append(f"Also typed as {also}.")
    lines.append(_origin(command))
    if command.name in ALSO_IN_MENUS:
        lines.append(f"Claudio also has this in the {ALSO_IN_MENUS[command.name]}.")
    after = " Type what goes after it, then send." if command.hint else ""
    lines.append(f"Use puts /{command.name} in the message box.{after}")
    return "\n\n".join(lines)


def _origin(command):
    if command.builtin:
        return "Comes with Claude Code."
    if ":" in command.name:
        return f"From the {command.name.split(':', 1)[0]} plugin."
    return "One of your skills or custom commands."


def put_in_draft(draft, command):
    """The message box's text with `command` at its start. A command already
    there is replaced and anything typed after it is kept, so choosing a
    command never loses words."""
    rest = draft.strip()
    if rest.startswith("/"):
        parts = rest.split(None, 1)
        rest = parts[1] if len(parts) > 1 else ""
    if rest:
        return f"/{command.name} {rest}"
    return f"/{command.name} " if command.hint else f"/{command.name}"


def _spoken(text):
    return _DASH.sub(", ", str(text or "")).translate(_SPOKEN).strip()
