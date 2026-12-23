"""The MCP servers dialog's words: the CLI's `get_mcp_status` report as list
rows and details, sorted so what can be used comes first. No wx.

A server that needs signing in has no tools, so it takes up no context and
there is nothing to switch. They are most of the list for anyone with
claude.ai connectors, so they share one row at the end, whose details name
them all.
"""

from dataclasses import dataclass, field

from spoken import count_of


# What each CLI status reads as, in the order the list shows them.
STATUS_WORDS = {
    "connected": "connected",
    "failed": "failed",
    "pending": "connecting",
    "disabled": "off",
    "needs-auth": "needs signing in",
}
_ORDER = list(STATUS_WORDS)

SIGN_IN_HELP = (
    "None of these can be used until you sign in to it. Sign in opens a "
    "server's sign-in page in your browser. A claude.ai connector, and a "
    "server Anthropic hosts for a plugin, is connected at claude.ai instead, "
    "under Settings, Connectors. Until then they have no tools, so they take "
    "up none of the conversation's context.")

# The scopes `claude mcp remove` reaches, and where each is configured as
# the confirmation and the outcome say it. A claude.ai connector is managed
# at claude.ai and a plugin's server is part of the plugin.
SCOPE_PLACES = {
    "local": "your settings for this project",
    "user": "your settings, for all your projects",
    "project": "this project's .mcp.json file",
}

# How much of a tool's description the details show.
DESCRIPTION_CHARS = 140


@dataclass(frozen=True)
class Server:
    name: str           # the CLI's name, which toggling and reconnecting take
    status: str         # the CLI's status word
    source: str         # where it is configured, as words
    # One of Claudio's own, which is never switched off: the CLI saves the
    # switch for the project, so turning selfdrive off breaks Self Drive there.
    builtin: bool
    scope: str = ""     # the CLI's scope word
    error: str = ""
    tools: tuple = field(default_factory=tuple)   # (name, description) pairs

    @property
    def title(self):
        """The name as a person reads it: "Gmail" for "claude.ai Gmail",
        "google-calendar" for a plugin's "plugin:pack:google-calendar"."""
        if self.name.startswith("claude.ai "):
            return self.name[len("claude.ai "):]
        if self.name.startswith("plugin:"):
            return self.name.rsplit(":", 1)[-1]
        return self.name

    @property
    def switchable(self):
        return not self.builtin and self.status != "needs-auth"

    @property
    def removable(self):
        return not self.builtin and self.scope in SCOPE_PLACES

    @property
    def is_on(self):
        return self.status != "disabled"


def parse(report):
    """The servers in a `get_mcp_status` report, in list order."""
    servers = []
    for raw in (report or {}).get("mcpServers") or []:
        if not isinstance(raw, dict) or not raw.get("name"):
            continue
        config = raw.get("config") or {}
        tools = tuple(
            (t.get("name", ""), t.get("description") or "")
            for t in raw.get("tools") or [] if isinstance(t, dict))
        servers.append(Server(
            name=raw["name"],
            status=raw.get("status") or "pending",
            source=_source(raw, config),
            builtin=config.get("type") == "sdk",
            scope=raw.get("scope") or "",
            error=raw.get("error") or "",
            tools=tools,
        ))
    return sorted(servers, key=_sort_key)


def _sort_key(server):
    rank = _ORDER.index(server.status) if server.status in _ORDER else len(_ORDER)
    return rank, server.builtin, server.title.lower()


def _source(raw, config):
    name = raw["name"]
    if config.get("type") == "sdk":
        return "Claudio"
    if raw.get("source") == "claudeai" or name.startswith("claude.ai "):
        return "a claude.ai connector"
    if name.startswith("plugin:"):
        parts = name.split(":")
        return f"the {parts[1]} plugin" if len(parts) > 2 else "a plugin"
    return {
        "user": "your settings",
        "project": "this project's .mcp.json",
        "local": "your settings for this project",
    }.get(raw.get("scope"), raw.get("scope") or "unknown")


def row(server, removed=False):
    """One list row: "hydra: connected, 15 tools, from your settings"."""
    if removed:
        return f"{server.title}: removed, usable until this conversation ends"
    parts = [STATUS_WORDS.get(server.status, server.status)]
    if server.status == "connected":
        parts.append(count_of(len(server.tools), "tool"))
    parts.append(f"from {server.source}")
    return f"{server.title}: {', '.join(parts)}"


@dataclass(frozen=True)
class Rows:
    """The list's rows: one per server that can be used or switched, then
    at most one for every server needing a sign-in."""
    servers: tuple      # a Server for each row before the sign-in row
    texts: tuple        # every row's text, the sign-in row included
    waiting: tuple      # the servers needing a sign-in
    removed: frozenset = frozenset()    # names removed in this conversation

    def server_at(self, index):
        return self.servers[index] if 0 <= index < len(self.servers) else None

    def index_of(self, name):
        return next((i for i, s in enumerate(self.servers) if s.name == name),
                    None)

    @property
    def sign_in_index(self):
        return len(self.servers) if self.waiting else None


def rows(servers, removed=frozenset()):
    """`removed`: the names removed while this conversation runs, which the
    CLI goes on reporting as they were (see mcp_config)."""
    shown = tuple(s for s in servers if s.status != "needs-auth")
    waiting = tuple(s for s in servers if s.status == "needs-auth")
    removed = frozenset(removed) & {s.name for s in shown}
    texts = [row(s, s.name in removed) for s in shown]
    if waiting:
        texts.append(f"{len(waiting)} more need signing in"
                     if shown else f"{len(waiting)} need signing in")
    return Rows(shown, tuple(texts), waiting, removed)


def details(server, removed=False):
    """The details box for one server: what state it is in and why, then
    its tools."""
    lines = [row(server, removed) + "."]
    if removed:
        lines.append(
            f"It is removed from {SCOPE_PLACES[server.scope]}, so a new "
            f"conversation will not have it. Claude Code keeps a server it "
            f"has started until the conversation ends, so Claude can use its "
            f"tools until then.")
    elif server.builtin:
        lines.append("Claudio uses this itself, so it cannot be switched "
                     "off here.")
    if server.status == "failed":
        lines.append(f"Error: {server.error}" if server.error
                     else "Claude Code gave no reason.")
        lines.append("Reconnect tries again.")
    elif server.status == "disabled":
        lines.append("It is off for this project. Switch it on to let "
                     "Claude use it again.")
    elif server.status == "pending":
        lines.append("Claude Code is still connecting to it.")
    if server.tools:
        lines.append("")
        lines.append("Tools:")
        lines.extend(_tool_line(name, description)
                     for name, description in server.tools)
    return "\n".join(lines)


def _tool_line(name, description):
    first = " ".join(description.split())
    if len(first) > DESCRIPTION_CHARS:
        first = first[:DESCRIPTION_CHARS].rsplit(" ", 1)[0] + "..."
    return f"{name}: {first}" if first else name


def sign_in_details(waiting):
    return "\n".join([SIGN_IN_HELP, ""]
                     + [f"{s.title}, {s.source}" for s in waiting])


def why_not(action, server, changing=None, removed=False, waiting=0):
    """Why the dialog's `action` cannot be done now, in a sentence, or None
    when it can. Its buttons stay enabled and say this when pressed: a
    disabled button leaves the Tab order and seems to vanish.

    `action` is "toggle", "reconnect", "remove", "add" or "sign_in";
    `server` the selected one or None; `changing` whether a change is under
    way; `removed` whether the selected one has been removed; `waiting` how
    many need signing in."""
    if changing:
        return "Wait for the change under way to finish."
    if action == "add":
        return None
    if action == "sign_in":
        return None if waiting else "No server needs signing in."
    if server is None:
        return "Choose a server in the list first."
    title = server.title
    if removed:
        return f"{title} is removed, so it cannot be changed."
    if (action == "toggle" and server.switchable
            or action == "remove" and server.removable):
        return None
    if server.builtin:
        return (f"{title} is part of Claudio, so it is not switched, "
                "reconnected or removed here.")
    if action == "toggle":
        return (f"{title} needs signing in before it can be switched. "
                "Press Sign in.")
    if action == "reconnect":
        if server.status in ("connected", "failed"):
            return None
        state = STATUS_WORDS.get(server.status, server.status)
        # "needs signing in" is a verb already; the others follow "is".
        verb = "" if server.status == "needs-auth" else "is "
        return (f"{title} {verb}{state}. Only a connected or failed "
                "server can be reconnected.")
    if server.name.startswith("claude.ai "):
        return (f"{title} is a claude.ai connector, so it is removed at "
                "claude.ai, under Settings, Connectors. Switch it off here "
                "instead.")
    if server.name.startswith("plugin:"):
        return (f"{title} comes with a plugin, and goes when the plugin is "
                "removed. Switch it off here instead.")
    return f"{title} is not set up anywhere Claudio can remove it from."


def remove_question(server):
    """The confirmation's text, naming everywhere the removal reaches."""
    text = f"Remove {server.title} from {SCOPE_PLACES[server.scope]}?"
    if server.scope == "user":
        text += " Every project loses it, not only this one."
    elif server.scope == "project":
        text += (" Anyone else who uses this project's .mcp.json file loses "
                 "it too.")
    return text + (" This conversation can still use it until it ends.")


def outcome(action, server_title, enabled=None, error=None, place=None):
    """What is said when a switch, a reconnect, an add, a removal or a
    sign-in answers. `place`: where a removed server was configured."""
    if action == "add":
        if error:
            return f"Could not add {server_title}. {error}"
        return f"Added {server_title}."
    if action == "remove":
        if error:
            return f"Could not remove {server_title}. {error}"
        return (f"Removed {server_title} from {place}. Claude can use it "
                f"until this conversation ends.")
    if action == "toggle":
        if error:
            verb = "on" if enabled else "off"
            return f"Could not switch {server_title} {verb}. {error}"
        if enabled:
            return f"{server_title} is on for this project."
        return (f"{server_title} is off for this project, until you switch "
                f"it on again.")
    if action == "sign_in":
        if error:
            error = error.replace(" → ", ", ").replace("`", "")
            return f"Could not sign in to {server_title}. {error}"
        return (f"Opening the sign-in page for {server_title} in your "
                f"browser. Sign in there, then come back to this window.")
    if error:
        return f"Could not reconnect {server_title}. {error}"
    return f"Reconnecting {server_title}."


def signed_in(server):
    return f"Signed in. {row(server)}"


def still_signing_in(server_title):
    return (f"Still waiting for the sign-in to {server_title}. If the browser "
            f"showed an error, press Sign in to try again.")
