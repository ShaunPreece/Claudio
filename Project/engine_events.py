"""What an Engine reports through `on_event`: one frozen dataclass per kind of
event. Only what nobody asked for travels this way: the streamed conversation,
the turn's state and the CLI's own changes. An answer to a request goes back
to its caller as a future (`Engine._request`).

No wx and no SDK imports, so the window, the tests and the DevTools checks
can all build and read these.

`idle` on a content event is True when no turn of the user's was waiting for
it (a background task's report), so it is shown without a focus move or an
end-of-turn cue.
"""

from dataclasses import dataclass
from typing import Any, get_args


@dataclass(frozen=True, slots=True)
class Ready:
    """The CLI is connected and has answered initialize. Follows `Models`,
    `Commands` and any `PermissionMode` the CLI started in."""


@dataclass(frozen=True, slots=True)
class Status:
    """The window's state word: "Working" or "Ready"."""
    text: str


@dataclass(frozen=True, slots=True)
class Models:
    """The initialize response's `models`: dicts of value, resolvedModel,
    displayName, description, supportsEffort and supportedEffortLevels.

    `configured`: the model the user's Claude Code configuration names, which
    is what Default runs; None when it names none."""
    models: list[dict[str, Any]]
    configured: str | None = None


@dataclass(frozen=True, slots=True)
class Commands:
    """The initialize response's slash commands: dicts of name,
    description, argumentHint, aliases and builtin (`slash_commands.parse`)."""
    commands: list[dict[str, Any]]


@dataclass(frozen=True, slots=True)
class ModelResolved:
    """The concrete model id behind a reply ("claude-opus-4-8")."""
    model: str


@dataclass(frozen=True, slots=True)
class Busy:
    busy: bool


@dataclass(frozen=True, slots=True)
class AssistantText:
    """One complete text block of a reply."""
    text: str
    idle: bool = False


@dataclass(frozen=True, slots=True)
class CommandOutput:
    """The output of a slash command the window ran (`/usage`)."""
    command: str
    text: str
    idle: bool = False


@dataclass(frozen=True, slots=True)
class TextDelta:
    """A piece of reply text as it is written, sent only to an Engine made
    with `stream_text`. The complete `AssistantText` still follows."""
    text: str
    idle: bool = False


@dataclass(frozen=True, slots=True)
class TextBlockEnd:
    idle: bool = False


@dataclass(frozen=True, slots=True)
class Thinking:
    text: str
    idle: bool = False


@dataclass(frozen=True, slots=True)
class ToolUse:
    name: str
    input: dict[str, Any]
    id: str
    idle: bool = False


@dataclass(frozen=True, slots=True)
class ToolResult:
    """`content` is the CLI's own: a string, a list of content blocks, or
    None (`stringify_tool_result` reads it)."""
    content: Any
    is_error: bool = False
    idle: bool = False


@dataclass(frozen=True, slots=True)
class System:
    """A CLI system message other than a task's: init, status,
    bridge_state, compaction and the rest. `data` is the raw message."""
    subtype: str
    data: dict[str, Any]


@dataclass(frozen=True, slots=True)
class Task:
    """A background task's system message (`tasks.TASK_SUBTYPES`). The raw
    payload, since `is_backgrounded` is only in that."""
    subtype: str
    data: dict[str, Any]


@dataclass(frozen=True, slots=True)
class Prompt:
    """The echo of a prompt, carrying the uuid file rewinds are keyed by."""
    uuid: str
    text: str


@dataclass(frozen=True, slots=True)
class RemotePrompt:
    """A prompt sent from the phone or claude.ai/code under Remote Control,
    whose echo is the only place its text appears."""
    text: str


@dataclass(frozen=True, slots=True)
class PermissionMode:
    """The CLI moved to `mode` for a reason of its own: the phone, leaving
    plan mode, or starting in another mode than the one asked for."""
    mode: str


@dataclass(frozen=True, slots=True)
class PermissionModeRefused:
    """The CLI would not take `mode`. `now` is the mode it is in, or None if
    the mode the window believes in is unchanged."""
    mode: str
    now: str | None
    reason: str


@dataclass(frozen=True, slots=True)
class ModelRefused:
    """The CLI would not take `model`. `now` is the model chosen instead of
    it: with `replaced`, a later choice, which stands; without, the one the
    CLI was already on. Either can be None, the user's default."""
    model: str | None
    now: str | None
    replaced: bool
    reason: str


@dataclass(frozen=True, slots=True)
class RateLimit:
    """The raw `rate_limit_info`, since the per-window figures exist only in
    the raw dict (`plan_usage`)."""
    raw: dict[str, Any]


@dataclass(frozen=True, slots=True)
class TurnResult:
    """A turn's end. `reason` is the CLI's terminal_reason ("completed",
    "aborted_tools", "prompt_too_long" ...), None on CLIs that predate it.
    `solicited` is False when no user turn was waiting on it, so its messages
    have already been shown live. `command` is the slash command the turn
    ran, or None."""
    reason: str | None = None
    is_error: bool = False
    api_status: int | None = None
    errors: tuple[str, ...] = ()
    solicited: bool = True
    command: str | None = None


@dataclass(frozen=True, slots=True)
class Error:
    message: str


@dataclass(frozen=True, slots=True)
class StartFailed:
    """The CLI could not be started or did not answer initialize. `message`
    says why, for the conversation."""
    message: str


@dataclass(frozen=True, slots=True)
class Stopped:
    """The CLI went away without being asked to, so nothing more can be sent.
    `reason` is the SDK's account, "" when the CLI just ended."""
    reason: str


@dataclass(frozen=True, slots=True)
class StartupTimeout:
    """The CLI did not answer initialize, and running without the user's
    own configuration might cure it."""


@dataclass(frozen=True, slots=True)
class CliShimBlocked:
    """The CLI did not answer initialize and `path` is a .cmd shim, which
    cannot carry the SDK's handshake (`updater.resolve_cli_exe`)."""
    path: str


EngineEvent = (
    Ready | Status | Models | Commands | ModelResolved | Busy | AssistantText
    | CommandOutput | TextDelta | TextBlockEnd | Thinking | ToolUse
    | ToolResult | System | Task | Prompt | RemotePrompt | PermissionMode
    | PermissionModeRefused | ModelRefused | RateLimit | TurnResult | Error
    | StartFailed | Stopped | StartupTimeout
    | CliShimBlocked
)

# Every event type, for a check that each has a handler.
ALL = get_args(EngineEvent)
