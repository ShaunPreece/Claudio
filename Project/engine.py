"""The bridge between the wxPython GUI (main thread) and the asyncio-based Claude
Agent SDK.

  - One asyncio loop runs on a background thread. GUI calls (send, interrupt,
    set_permission_mode ...) schedule coroutines on it.
  - The engine reports back through on_event with an `engine_events` event,
    ON THE BACKGROUND THREAD, so the GUI marshals to the main thread itself.
  - Tool permission requests go to permission_handler, an async callable
    supplied by the GUI that resolves to True (approve),
    ALLOW_FOR_CONVERSATION (approve this tool until the conversation ends),
    False (deny) or a string (deny, telling Claude why).
  - An MCP server asking the user for input (elicitation) goes to
    elicitation_handler, which resolves to the answer for the server.

No wx here, so the SDK plumbing can be exercised without a window.
"""

import asyncio
import concurrent.futures
import json
import os
import threading
import time
from collections import deque

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeAgentOptions,
    ClaudeSDKClient,
    HookMatcher,
    PermissionResultAllow,
    PermissionResultDeny,
    PermissionUpdate,
    RateLimitEvent,
    ResultMessage,
    StreamEvent,
    SystemMessage,
    TextBlock,
    ThinkingBlock,
    ToolResultBlock,
    ToolUseBlock,
    UserMessage,
)

# Private: the public receive_messages() runs every raw message through this
# and silently drops the types it does not model, command_lifecycle among them,
# which is the only signal that a Remote Control prompt has started a turn.
from claude_agent_sdk._internal.message_parser import parse_message
from claude_agent_sdk.types import PermissionRuleValue

import applog
import elicitation
import engine_events as ev
import tasks
import updater
from system_names import OS_NAME


# Gives an SDK session the to-do list tools the terminal always has
# (DevTools/todo_list_probe.py). Without it Claude keeps no list Claudio can
# show (`todo_list.py`). Set only when the user has not set it: the SDK puts
# `env` over the inherited environment, so it would override their choice.
TODO_TOOLS_SWITCH = "CLAUDE_CODE_ENABLE_TODO_TOOLS"


def system_cli_path():
    """The real executable of the user's own Claude Code, or None if it is not
    installed, which callers treat as "offer to install".

    Passed to the SDK as cli_path because its own resolver PREFERS the
    claude.exe bundled in the package, which drifts from the user's install and
    makes the updater a no-op. Not shutil.which() either: that can return npm's
    claude.cmd shim, which no streaming session survives.
    """
    return updater.resolve_cli_exe()


def _local_command(raw):
    """The name of the slash command ("usage", "context") whose output or
    result `raw` is, or None.

    A command the CLI runs itself, with no model turn, answers with an
    assistant message carrying `local_command_run` and then a result carrying
    `local_command`. Both fields are dropped by the SDK's parser, so they are
    read from the raw message (DevTools/slash_output_probe.py)."""
    run = raw.get("local_command_run")
    if isinstance(run, dict):
        return run.get("command") or None
    return raw.get("local_command") or None


def _list_of(info, key):
    value = info.get(key)
    return value if isinstance(value, list) else []


# Lines of CLI stderr kept, enough to carry the tail of a startup failure.
STDERR_KEEP = 60
# How long the CLI is given to report its MCP servers. Asked while a tool
# request waits, so a stall must not hold the turn.
MCP_STATUS_TIMEOUT_S = 5
# How long switching a server or reconnecting it may take: switching one on
# connects it, and a remote server can be slow to answer.
MCP_CHANGE_TIMEOUT_S = 30
# A running session notices a server `claude mcp add` has just written only
# after a delay, measured at 0.7 to 1.7 seconds, and until then switching it
# on fails with "Server not found" (DevTools/mcp_add_probe.py --timing).
MCP_ADDED_WAIT_S = 5
MCP_ADDED_RETRY_S = 0.5
# How long a control request of our own may take. Each is answered by the CLI
# without a model turn, mid-turn included, so a long wait means it is stuck.
CONTROL_TIMEOUT_S = 15
# How long the CLI is given to report its settings. Asked while connecting, so
# a stall must not hold the window's start.
SETTINGS_TIMEOUT_S = 5
# How long shutdown gives the CLI to stop the tasks still running, all at once.
TASK_STOP_TIMEOUT_S = 5
# How long a closing process waits for its engines to finish shutting down:
# the task stops above plus the SDK's own close, which allows the CLI 5 s to
# exit on its own and 5 s more after terminating it.
SHUTDOWN_WAIT_S = 20

# Loop threads of engines told to shut down. A daemon thread dies with the
# process, so one that exits straight after closing its window would cut the
# shutdown short; `wait_for_shutdowns` lets it finish.
_closing = []
_closing_lock = threading.Lock()


def wait_for_shutdowns(timeout=SHUTDOWN_WAIT_S):
    """Block until every engine told to shut down has finished, or `timeout`
    seconds have passed. For the end of the process, once no window is left
    to freeze."""
    deadline = time.monotonic() + timeout
    with _closing_lock:
        threads = list(_closing)
    for thread in threads:
        thread.join(max(0.0, deadline - time.monotonic()))


class ControlRequestFailed(Exception):
    """The CLI refused a control request, or never answered it. The message
    is fit to show the user."""


NOT_RUNNING = "Claude is not running."
STOPPED = "Claude has stopped."


def _settle(future, result=None, error=None):
    """Complete `future` unless it already is. A request is settled by its
    own coroutine or by shutdown, whichever comes first."""
    try:
        if error is not None:
            future.set_exception(error)
        else:
            future.set_result(result)
    except concurrent.futures.InvalidStateError:
        pass


def refused(message=NOT_RUNNING):
    """A request answer that has already failed with `message`, for a caller
    with no engine to ask."""
    future = concurrent.futures.Future()
    future.set_exception(ControlRequestFailed(message))
    return future


# The tools that change files, which `Engine.tool_guard` can refuse. A hook,
# not can_use_tool, which auto and accept-edits skip. The shell is left out on
# purpose: it does the log reading a drive needs, and matching dangerous
# commands by pattern both over- and under-blocks.
GUARDED_TOOLS = ("Edit", "Write", "MultiEdit", "NotebookEdit")

# A permission handler's answer meaning "allow, and stop asking about this tool
# for the rest of the conversation". The CLI is given the rule rather than the
# app keeping its own list, so the rule is in /permissions and the Permission
# rules window with every other, and the CLI stops asking without a round trip.
ALLOW_FOR_CONVERSATION = object()


class _ToolRules(PermissionUpdate):
    """Rules for whole tools, sent with no `ruleContent`. The SDK sends a
    missing one as null, and the CLI silently drops a rule holding a null: it
    goes on asking, and the rule is not listed (confirmed against Claude Code
    2.1.319 and SDK 0.2.165)."""

    def to_dict(self):
        update = super().to_dict()
        for rule in update.get("rules") or ():
            if rule.get("ruleContent") is None:
                rule.pop("ruleContent", None)
        return update

# How long after a turn ends the start of a new CLI turn is still read as the
# answer to a prompt injected into that turn (see _adopt_continuation).
#
# The start is the turn's init message, which normally arrives within a second
# of the result. The window is sized for the fallback signal, the first
# assistant token of a fresh API call: over 60 real continuations its median
# was 9.5 s and 58 came inside 30 s, while genuine background output after a
# clean turn sat between 47 s and 682 s. A tighter value misreads a
# continuation as background output, the expensive direction.
CONTINUATION_GRACE_SECONDS = 30.0


class Engine:
    """Owns the background asyncio loop and the ClaudeSDKClient."""

    def __init__(self, on_event, permission_handler, cwd=None, resume=None,
                 resume_at=None, model=None, effort=None, permission_mode="default",
                 stream_log=None, skip_user_config=False, mcp_servers=None,
                 allowed_tools=None, builtin_tools=None, strict_mcp=False,
                 system_prompt_extra="", stream_text=False,
                 elicitation_handler=None, allowed_always=()):
        """
        on_event(event) is called on the background thread with an
            `engine_events.EngineEvent`.
        permission_handler(tool_name, tool_input, ctx) -> awaitable of True,
            ALLOW_FOR_CONVERSATION, False, or a refusal message for Claude.
        resume: a session id to continue, or None for a fresh session.
        resume_at: with `resume`, the uuid of the last message to keep. The
            CLI loads the conversation up to it, and the next prompt carries
            on from there, leaving everything after it out of the saved
            history too.
        model: an alias ("opus", "sonnet" ...) or None for the CLI default.
        effort: "low" ... "max", or None for the CLI's own setting.
        skip_user_config: load none of the user's on-disk configuration, the
            recovery path when that configuration stalls startup.
        stream_log: an optional StreamLog for raw-message diagnostics.
        mcp_servers, allowed_tools: a tool surface of the session's own. Self
            Drive passes its driving tools and a list that keeps the session
            away from Bash and Edit. Empty is the SDK default for both.
            NEVER `allowed_tools` on a conversation engine: it restricts the
            session to what it names. Narrow one with `builtin_tools`.
        builtin_tools: the only built-in tools this session has, or None for
            all of them. MCP tools are unaffected. The CLI enforces it, so a
            session with a job of its own cannot be talked out of it, and a
            built-in tool added by a later CLI stays out.
        strict_mcp: only `mcp_servers`, none of the user's own MCP servers.
        system_prompt_extra: standing instructions appended to the system
            prompt, which unlike a first message survives compaction.
        stream_text: also report reply text as it is written (`TextDelta`
            and `TextBlockEnd`), for speaking a reply before it is finished.
            The complete `AssistantText` still follows each block.
        elicitation_handler(request) -> awaitable of the answer body
            (`elicitation.answer`), where request is an `elicitation.Request`.
            None declines every request, as the TypeScript SDK does when it
            has no handler.
        """
        self.on_event = on_event
        self.permission_handler = permission_handler
        self.elicitation_handler = elicitation_handler
        # Tools allowed for the rest of this conversation. A new conversation
        # starts with none; an engine restarted on the same conversation (a
        # rewind) is handed the old engine's.
        self._allowed_always = set(allowed_always)
        # One permission question per tool at a time. See `_can_use_tool`.
        self._tool_turns = {}
        # The latest TodoWrite list, from a CLI that keeps the list that way.
        # See `todo_list`.
        self.todos = None
        # `tool_guard(tool_name) -> reason or None`, asked before every file
        # edit whatever the permission mode. See `_pre_tool_use`.
        self.tool_guard = None
        self.cwd = cwd
        self.resume = resume
        self._resume_at = resume_at
        self.skip_user_config = skip_user_config
        self._model = model
        self._effort = effort
        self._permission_mode = permission_mode
        self._log = stream_log
        self._mcp_servers = mcp_servers or {}
        self._allowed_tools = list(allowed_tools or [])
        self._builtin_tools = (None if builtin_tools is None
                               else list(builtin_tools))
        self._strict_mcp = bool(strict_mcp)
        self._system_prompt_extra = system_prompt_extra or ""
        self._stream_text = bool(stream_text)

        # The SDK discards the CLI's stderr unless a callback is registered, so
        # without this a failure to start carries no explanation at all.
        self._stderr_lines = deque(maxlen=STDERR_KEEP)
        # The path handed to the SDK: a shim and a bare .exe fail for
        # different reasons, so a startup error names which it was.
        self._cli_path = None

        # User-turn counter and position within the turn, stamped onto logged
        # messages so a reply landing in the wrong turn is obvious.
        self._turn = 0
        self._seq = 0
        # The one task draining the message stream for the whole session.
        self._reader_task = None
        self._shutting_down = False

        self.loop = None
        self.client = None
        # True from the end of `client.connect()` until shutdown, or until the
        # CLI stops. `client` is set before connect, and every SDK call raises
        # until connect has started the CLI, so what is sent to it checks this
        # rather than `client`.
        self._connected = False
        # Whether the CLI has gone without being asked to.
        self.stopped = False
        # Held while the mode, model or effort is chosen, and while
        # connecting ends: a choice made in between is then either sent by the
        # one who made it or found by `_changed_since`, never both or neither.
        # Reentrant, since `_note_cli_mode` reports out through on_event.
        self._choices = threading.RLock()
        self._busy = False
        # Mid-turn injection bookkeeping (see _send and _adopt_continuation).
        # _injected_in_turn: a prompt was written into the turn in flight, so
        # the CLI may answer it in a NEW turn. _continuation_deadline:
        # monotonic time until which assistant content is read as that new
        # turn; 0.0 when none is expected.
        self._injected_in_turn = False
        self._continuation_deadline = 0.0
        # Whether the turn in flight has produced assistant content yet. A turn
        # we opened speaks before it ends, so a result arriving while this is
        # False closed an earlier CLI turn, and our prompt is still unanswered.
        self._turn_had_content = False
        # uuids of Remote Control prompts the CLI has started on. The echo of a
        # prompt carrying one of them came from the phone or claude.ai/code;
        # every other echo is a prompt this engine sent. An echo's
        # `origin: human` does not tell them apart.
        self._remote_prompts = set()
        # Modes asked for through set_permission_mode whose echo from the CLI
        # has not arrived yet (see _note_cli_mode).
        self._mode_requests = deque()
        # The mode the CLI last confirmed it is in, which a refused change
        # goes back to.
        self._cli_mode = self._permission_mode
        # The model last taken by the CLI, for the same reason.
        self._cli_model = self._model
        # Whether the user has been told, since the last turn began, that a
        # message could not be read.
        self._unread_said = False
        # The model the user's configuration names, or None when it names none
        # (see _read_configured_model).
        self._configured_model = None
        # ids of the CLI's tasks that have started and not reported an end,
        # foreground and background alike. See `_stop_live_tasks`.
        self._live_tasks = set()
        # Answers handed out by `_request` and not yet settled.
        self._requests = set()

        self._thread = threading.Thread(
            target=self._run_loop, name="claude-engine", daemon=True
        )
        self._ready = threading.Event()

    # ---- lifecycle -------------------------------------------------------

    def start(self):
        """Start the background loop. Connecting completes asynchronously and
        reports `Ready` or `Error` through on_event."""
        self._thread.start()
        self._ready.wait()

    def _run_loop(self):
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        self.loop.create_task(self._connect())
        self._ready.set()
        self.loop.run_forever()

    def _build_options(self):
        """The session's ClaudeAgentOptions. Apart in one place so the
        whole surface handed to the CLI can be read, and tested, at
        once."""
        return ClaudeAgentOptions(
            cwd=self.cwd,
            # The SDK's default is 1 MB per JSON message, and one base64
            # screenshot in a Read result exceeds it. The message is then
            # silently dropped, which looks like a crash mid-turn. An attached
            # image is downscaled before it gets here (a 1290 by 2796 PNG
            # arrives as 923 by 2000), so a big file is not the risk its size
            # suggests: check what goes on the wire first.
            max_buffer_size=10 * 1024 * 1024,
            permission_mode=self._permission_mode,
            model=self._model,
            effort=self._effort,
            can_use_tool=self._can_use_tool,
            # A hook, not can_use_tool: auto and accept-edits modes approve
            # an edit without ever asking can_use_tool.
            hooks={"PreToolUse": [HookMatcher(
                matcher="|".join(GUARDED_TOOLS),
                hooks=[self._pre_tool_use])]},
            include_partial_messages=self._stream_text,
            # Backs up each file before Claude's file tools change it, which
            # is what rewind_files restores. The terminal always does this;
            # under the SDK it is off unless asked for.
            enable_file_checkpointing=True,
            env=({} if TODO_TOOLS_SWITCH in os.environ
                 else {TODO_TOOLS_SWITCH: "1"}),
            # The terminal's configuration (CLAUDE.md, settings, MCP
            # servers, slash commands), which the SDK otherwise skips. An
            # empty list loads none of it: the recovery path when the
            # user's config, usually an MCP server or hook, stalls startup.
            setting_sources=(
                [] if self.skip_user_config else ["user", "project", "local"]
            ),
            # The SDK only pipes the CLI's stderr when this is set.
            stderr=self._on_cli_stderr,
            system_prompt={
                "type": "preset",
                "preset": "claude_code",
                "append": (
                    "\n\nCLAUDIO ENVIRONMENT\n"
                    f"You are running inside Claudio, a {OS_NAME} desktop "
                    "application that drives Claude Code via the Claude "
                    "Agent SDK. There is no terminal in this session. "
                    f"Tool approval prompts are handled by native {OS_NAME} "
                    "dialogs, not terminal key-presses. The user types in "
                    "a GUI message box and reads replies in a read-only "
                    "text box, where Markdown is shown as formatted text. "
                    "References to terminal "
                    "spinners, colour codes, and interactive pickers do "
                    "not apply here.\n"
                    "Anything meant for the user must be written as "
                    "visible reply text, never only in your thinking: "
                    "thinking may be hidden or summarised, and many "
                    "users never see it. When the user sends a message "
                    "while you are working, answer it in visible text "
                    "before continuing.\n"
                    "Text the user is meant to copy, such as a command to "
                    "run or a prompt to paste somewhere else, goes in a "
                    "fenced code block, never a quote or plain prose: "
                    "Claudio's Copy code finds code and nothing else, and "
                    "selecting a passage by hand with a screen reader is "
                    "slow.\n"
                    # The CLI inlines an @ mention only up to 256 KB
                    # (DevTools/attach_image_check.py --size); a bigger file
                    # arrives as its bare path.
                    "A file the user inserts reaches you as an @ mention. "
                    "Claude Code includes only small files itself, so a "
                    "larger one arrives as just its path: read it with the "
                    "Read tool and carry on, without remarking that it was "
                    "not included."
                    + self._system_prompt_extra
                ),
            },
            mcp_servers=self._mcp_servers,
            strict_mcp_config=self._strict_mcp,
            tools=self._builtin_tools,
            allowed_tools=self._allowed_tools,
            # can_use_tool can only allow or deny, never return an answer,
            # so an approved AskUserQuestion reads as "skipped". Disallowed,
            # Claude asks in plain text, which is also easier to answer
            # with a screen reader than a multiple-choice widget.
            disallowed_tools=["AskUserQuestion"],
            resume=self.resume,
            # Never with resume_drops_turn: it refuses a cut that drops more
            # than one turn (DevTools/conversation_rewind_check.py).
            resume_session_at=self._resume_at,
            extra_args={
                # The CLI echoes each prompt it receives. A Remote Control
                # prompt reaches the stream no other way, so without this
                # its text is never seen here.
                "replay-user-messages": None,
                # Makes Bypass permissions REACHABLE, it does not turn it
                # on: the session still starts in permission_mode above.
                # Without it the CLI refuses every later switch into
                # bypassPermissions with error_code bypass_not_launched,
                # since the process was not launched with
                # --dangerously-skip-permissions. Measured against Claude
                # Code 2.1.289; see DevTools\permission_mode_switch_check.py.
                "allow-dangerously-skip-permissions": None,
            },
            # None when Claude is not installed: CLINotFoundError.
            cli_path=system_cli_path(),
        )

    async def _connect(self):
        try:
            # Read before the options are, so a choice made in between counts
            # as made since.
            launched = self._permission_mode, self._model, self._effort
            self._cli_mode, self._cli_model, _ = launched
            options = self._build_options()
            self._cli_path = options.cli_path
            self.client = ClaudeSDKClient(options)
            await self.client.connect()
            self._take_elicitations()
            # Before `_connected`, so no prompt can be sent while it waits.
            self._configured_model = await self._read_configured_model()
            info = await self._server_info()
            with self._choices:
                self._connected = not self._shutting_down
                # Before `Ready`, so the welcome spoken at ready can name the
                # concrete model and the mode the CLI actually started in.
                # Settings or policy can refuse the mode asked for (Auto
                # disabled): the CLI then starts in Manual.
                held = self._changed_since(
                    *launched, info.get("current_permission_mode"))
            self._log_event("connect", ok=True, resume=self.resume,
                            model=self._model, effort=self._effort,
                            cwd=str(self.cwd))
            # The reader starts BEFORE `Ready`, so no message slips past unread.
            if self._reader_task is None:
                self._reader_task = self.loop.create_task(self._reader())
            for change in held:
                await change
            self.on_event(ev.Models(_list_of(info, "models"),
                                    self._configured_model))
            self.on_event(ev.Commands(_list_of(info, "commands")))
            self.on_event(ev.Ready())
        except Exception as exc:
            self._log_event("connect", ok=False, error=str(exc),
                            skip_user_config=self.skip_user_config)
            self.on_event(ev.StartFailed(self._startup_error_message(exc)))
            # A stall's cure, dropping the user's config, changes what Claude
            # can do, so it is offered rather than applied. Never on a shim,
            # which config cannot cure, and never on a run that already skipped
            # the config, or the offer would loop.
            if self._is_startup_timeout(exc):
                if self._is_shim_cli():
                    self.on_event(ev.CliShimBlocked(str(self._cli_path)))
                elif not self.skip_user_config:
                    self.on_event(ev.StartupTimeout())

    def _changed_since(self, mode, model, effort, started_in):
        """The changes to send for what was chosen since the CLI was launched
        with `mode`, `model` and `effort`, as coroutines. Nothing could be
        sent while it was starting. `started_in` is the mode it reports
        starting in, reported on when no other has been chosen since."""
        changes = []
        if self._permission_mode == mode:
            self._note_cli_mode(started_in)
        else:
            self._cli_mode = started_in or mode
            self._mode_requests.append(self._permission_mode)
            changes.append(self._apply_permission_mode(self._permission_mode))
        if self._model != model:
            changes.append(self._apply_model(self._model))
        if self._effort != effort:
            changes.append(self._apply_effort(self._effort))
        return changes

    async def _server_info(self):
        """The CLI's initialize response, or {} if it cannot be had. Its
        `models` (value, resolvedModel, displayName, description,
        supportsEffort, supportedEffortLevels) are the ones this account is
        offered; its `commands` (name, description, argumentHint, aliases,
        builtin) are the slash commands an SDK session can type."""
        try:
            return await self.client.get_server_info() or {}
        except Exception as exc:
            self._log_event("server_info_error", error=str(exc))
            return {}

    async def _read_configured_model(self):
        """The model a session launched with no --model runs, when the user's
        configuration names one: ANTHROPIC_MODEL, else the settings files'
        `model`. None when neither does, or the CLI cannot say, and the
        account's default is then what runs.

        The CLI's own model list ignores both: its "default" entry is always
        the account's default (DevTools/default_model_probe.py)."""
        try:
            answer = await self._control({"subtype": "get_settings"},
                                         timeout=SETTINGS_TIMEOUT_S)
        except ControlRequestFailed:
            return None
        effective = answer.get("effective") or {}
        model = ((effective.get("env") or {}).get("ANTHROPIC_MODEL")
                 or os.environ.get("ANTHROPIC_MODEL")
                 or effective.get("model"))
        return None if model == "default" else model or None

    async def mcp_status(self):
        """The CLI's report on each MCP server and its tools, with their
        labels, or None if it cannot be had. Runs on the engine loop."""
        if not self.client:
            return None
        try:
            return await asyncio.wait_for(self.client.get_mcp_status(),
                                          MCP_STATUS_TIMEOUT_S)
        except Exception as exc:
            self._log_event("mcp_status_error", error=str(exc))
            return None

    # ---- CLI stderr ------------------------------------------------------

    def _on_cli_stderr(self, line):
        """One line of the CLI's stderr, from the SDK's reader task. A pure
        diagnostic path, so it swallows its own errors."""
        try:
            # str() so the buffer holds only str: the join in
            # _startup_error_message must not raise while explaining a failure.
            text = str(line or "").rstrip()
            if not text:
                return
            self._stderr_lines.append(text)
            self._log_event("cli_stderr", line=text[:500])
        except Exception:  # noqa: S110, BLE001 - the docstring says why
            pass

    def recent_stderr(self, limit=12):
        """The most recent CLI stderr lines, oldest first."""
        lines = list(self._stderr_lines)
        return lines[-limit:] if limit else lines

    @staticmethod
    def _is_startup_timeout(exc):
        """True for the SDK's initialize-handshake timeout."""
        return "control request timeout" in str(exc).lower()

    def _is_shim_cli(self):
        """True if the CLI path is a wrapper script, on which a session hangs
        at connect while one-shot commands such as `claude auth status` still
        work."""
        return updater.is_shim_path(self._cli_path)

    def _startup_error_message(self, exc):
        """Turn a failed connect into something the user can act on.

        "Control request timeout: initialize" means the CLI launched and went
        silent for 60 seconds while the SDK waited for its handshake. A missing
        install or a login problem fails differently and at once; the usual
        cause is the user's own configuration, typically an MCP server that
        spawns a local program.
        """
        if not self._is_startup_timeout(exc):
            return f"Could not start Claude: {exc}"
        parts = [
            "Could not start Claude. It launched, but never finished starting "
            "up, so Claudio stopped waiting after 60 seconds.",
            "",
        ]
        if self._is_shim_cli():
            parts += [
                "Claudio ended up talking to a wrapper script instead of the "
                "real Claude Code program:",
                f"    {self._cli_path}",
                "",
                "One-off commands work through that wrapper, which is why "
                "signing in succeeded, but a live conversation cannot pass "
                "through it. Claudio normally finds the real program behind "
                "such a wrapper by asking Claude Code itself, so reaching this "
                "message means that lookup failed too.",
            ]
            return "\n".join(parts)
        parts += [
            "This is usually caused by something in your own Claude "
            "configuration hanging on startup, most often an MCP server that "
            "has to launch a local program. Your account and your Claude "
            "installation are probably fine.",
        ]
        stderr = self.recent_stderr()
        if stderr:
            parts.append("")
            parts.append("Claude reported this while it was starting:")
            parts.extend(stderr)
        return "\n".join(parts)

    # ---- permission bridge ----------------------------------------------

    @property
    def tools_allowed_always(self):
        return frozenset(self._allowed_always)

    async def _can_use_tool(self, tool_name, tool_input, ctx):
        # ONE QUESTION PER TOOL AT A TIME, for every way of answering (dialog,
        # voice, listen lock). Parallel calls to one tool arrive together, and
        # the CLI keeps asking about the ones sent before it had the rule
        # below; a request waits here until the question ahead of it is
        # answered, then finds an "allow for this conversation" recorded.
        # That is the only "already allowed" check: none per route.
        # Always registered, and only ever asks the user. "auto" is Claude
        # Code's own classifier mode; there is no app-side approve-everything.
        turn = self._tool_turns.setdefault(tool_name, asyncio.Lock())
        async with turn:
            if tool_name in self._allowed_always:
                return PermissionResultAllow(updated_input=tool_input)
            answer = await self.permission_handler(tool_name, tool_input, ctx)
            if answer is ALLOW_FOR_CONVERSATION:
                self._allowed_always.add(tool_name)
        if answer is True:
            return PermissionResultAllow(updated_input=tool_input)
        if answer is ALLOW_FOR_CONVERSATION:
            return PermissionResultAllow(
                updated_input=tool_input,
                updated_permissions=[_ToolRules(
                    type="addRules",
                    rules=[PermissionRuleValue(tool_name=tool_name)],
                    behavior="allow", destination="session")])
        message = answer if isinstance(answer, str) else "Denied by the user."
        return PermissionResultDeny(message=message, interrupt=False)

    def _take_elicitations(self):
        """Answer the CLI's `elicitation` control requests here.

        The Python SDK has no elicitation callback and refuses the request as
        an unsupported subtype, which fails the MCP server's tool call. So the
        query's handler for incoming control requests is wrapped, on this
        instance only: every other subtype still reaches the SDK's own. The
        SDK runs each request as a task it cancels on control_cancel_request,
        so a request withdrawn by the CLI cancels the handler's await
        (DevTools/elicitation_probe.py)."""
        query = self.client._query
        handle_others = query._handle_control_request

        async def handle(request):
            body = request.get("request") or {}
            if body.get("subtype") != "elicitation":
                await handle_others(request)
                return
            reply = await self._answer_elicitation(body)
            await query.transport.write(json.dumps({
                "type": "control_response",
                "response": {"subtype": "success",
                             "request_id": request["request_id"],
                             "response": reply},
            }) + "\n")

        query._handle_control_request = handle

    async def _answer_elicitation(self, body):
        request = elicitation.read_request(body)
        self._log_event("elicitation", server=request.server, mode=request.mode,
                        fields=len(request.fields))
        if self.elicitation_handler is None:
            return elicitation.answer(elicitation.DECLINE)
        try:
            reply = await self.elicitation_handler(request)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            # Cancel, not decline: nobody said no, the question was lost. Never
            # no answer at all, or the server's tool call waits for good.
            self._log_event("elicitation_error", error=str(exc))
            reply = elicitation.answer(elicitation.CANCEL)
        self._log_event("elicitation_answer", action=reply.get("action"))
        return reply

    async def _pre_tool_use(self, input_data, _tool_use_id, _context):
        guard = self.tool_guard
        reason = guard(input_data.get("tool_name")) if guard else None
        if not reason:
            return {}
        return {"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }}

    # ---- sending a prompt ------------------------------------------------

    def is_busy(self):
        """True while a turn is in flight. Advisory only: a prompt sent now is
        injected into the running turn, not refused."""
        return self._busy

    def send(self, text):
        """Send a user prompt. False while there is no live connection,
        connecting included, so the caller can hold the prompt and send it at
        `Ready`."""
        if not self.loop or not self._connected:
            return False
        asyncio.run_coroutine_threadsafe(self._send(text), self.loop)
        return True

    async def _send(self, text):
        # Write-only: the one persistent _reader drains ALL output, so output
        # arriving between turns (a background task, an autonomous
        # continuation) is consumed at once instead of leaking into the next
        # turn as a "one behind" reply.
        #
        # _busy is read and set before the first await, on the engine loop, so
        # two racing sends are ordered: the first opens the turn, the second
        # injects into it.
        injected = self._busy
        if injected:
            # The CLI USUALLY folds a prompt written mid-turn into that turn,
            # answered under the same ResultMessage, so the turn accounting is
            # left alone (DevTools/mid_turn_query_spike.py). A write landing
            # just after the CLI commits the turn is answered in a fresh turn
            # instead, which _adopt_continuation catches.
            self._injected_in_turn = True
            self._log_event("turn_inject", turn=self._turn, chars=len(text),
                            preview=text[:120])
        else:
            self._injected_in_turn = False
            self._continuation_deadline = 0.0
            self._open_turn()
            self._log_event("turn_start", turn=self._turn, chars=len(text),
                            preview=text[:120])
        try:
            await self.client.query(text)
        except Exception as exc:
            self._log_event("turn_error", turn=self._turn, error=str(exc))
            self.on_event(ev.Error(str(exc)))
            # No result will come to clear a turn whose opening write failed.
            # An injected prompt's turn is still live and delivers its own.
            if not injected:
                self._clear_busy_if_set()

    def _open_turn(self):
        self._busy = True
        self._turn += 1
        self._seq = 0
        self._turn_had_content = False
        self._unread_said = False
        self.on_event(ev.Busy(True))
        # Field 0 of the status bar is a STATE word, so it reads the
        # same whoever is looking: Ready, or Working.
        self.on_event(ev.Status("Working"))

    async def _reader(self):
        """The single message pump for the session, running until disconnect.
        Reading never pauses between turns, so nothing is left buffered.

        THE RAW STREAM, parsed here: the SDK's public `receive_messages`
        drops `command_lifecycle`, the only sign a phone prompt started."""
        reason = ""
        try:
            async for raw in self.client._query.receive_messages():
                try:
                    self._read_message(raw)
                except Exception as exc:
                    self._message_unread(raw, exc)
        except Exception as exc:
            reason = str(exc) or type(exc).__name__
        # A stream closing during shutdown is expected, not a fault.
        if self._shutting_down:
            self._clear_busy_if_set()
            return
        self._log_event("reader_end", error=reason)
        self._connected = False
        self.stopped = True
        # Or the CLI exiting mid-turn strands the window as "working".
        self._clear_busy_if_set()
        self.on_event(ev.Stopped(reason))

    def _message_unread(self, raw, exc):
        """One message could not be parsed or handled. Reading goes on, or
        the rest of the session would be lost with it."""
        self._log_event("msg_error", type=raw.get("type"),
                        subtype=raw.get("subtype"),
                        error=f"{type(exc).__name__}: {exc}")
        # Once a turn: whatever is wrong with one message is likely to be
        # wrong with the ones like it.
        if not self._unread_said:
            self._unread_said = True
            self.on_event(ev.Error(
                "A message from Claude Code could not be read, so something "
                "may be missing here."))
        if raw.get("type") == "result":
            # Unreadable or not, it ends the turn.
            self._finish_turn(idle=not self._busy)

    def _read_message(self, raw):
        if raw.get("type") == "command_lifecycle":
            self._on_command_lifecycle(raw)
            return
        msg = parse_message(raw)
        if msg is None:
            self._log_event("msg_unparsed", type=raw.get("type"),
                            subtype=raw.get("subtype"),
                            keys=sorted(raw))
            return
        if isinstance(msg, StreamEvent):
            # Not counted or logged: a reply arrives as hundreds of
            # these, and the complete message follows them anyway.
            self._on_stream_event(msg)
            return
        self._note_prompt(msg)
        self._adopt_continuation(msg)
        self._seq += 1
        # idle: no user turn is waiting on this message, e.g. a background
        # task finishing. It is shown live but takes no focus and fires no
        # end-of-turn cue.
        idle = not self._busy
        command = _local_command(raw)
        self._log_message(self._turn, self._seq, msg, idle=idle,
                          command=command)
        self._handle_message(msg, idle=idle, command=command)
        if isinstance(msg, AssistantMessage) and not idle:
            self._turn_had_content = True
        if isinstance(msg, ResultMessage):
            self._finish_turn(idle)

    def _finish_turn(self, idle):
        """A result has arrived: clear busy if a user turn was waiting on it,
        and note whether the CLI may open another for a prompt of ours."""
        self._seq = 0
        # A continuation turn is expected when either:
        # - a prompt was injected into this turn, and the CLI may answer it in
        #   a new turn rather than having folded it in;
        # - a solicited turn ended without speaking, so this result closed an
        #   earlier CLI turn and our prompt is unanswered. Nothing else
        #   re-arms that case, and the phase slip is then permanent. An idle
        #   result closes a turn we never owned, and arming on it would
        #   announce the next background segment as a reply.
        # Both flags clear here, so an ordinary turn never arms.
        expect_continuation = self._injected_in_turn or (
            not idle and not self._turn_had_content
        )
        self._continuation_deadline = (
            time.monotonic() + CONTINUATION_GRACE_SECONDS
            if expect_continuation
            else 0.0
        )
        self._log_event("turn_end", turn=self._turn, idle=idle,
                        injected=self._injected_in_turn,
                        spoke=self._turn_had_content,
                        armed=expect_continuation)
        self._injected_in_turn = False
        self._turn_had_content = False
        self._clear_busy_if_set()

    def _on_stream_event(self, msg):
        # A subagent's partial output is its own working, not the reply.
        if msg.parent_tool_use_id:
            return
        event = msg.event or {}
        kind = event.get("type")
        idle = not self._busy
        if kind == "content_block_delta":
            delta = event.get("delta") or {}
            if delta.get("type") == "text_delta" and delta.get("text"):
                self.on_event(ev.TextDelta(delta["text"], idle))
        elif kind == "content_block_stop":
            self.on_event(ev.TextBlockEnd(idle))

    def _on_command_lifecycle(self, raw):
        """A Remote Control prompt moving through the CLI's queue: "queued",
        "started", then "completed" after its result. Prompts this engine
        sends raise none of these."""
        state = raw.get("state")
        uuid = raw.get("command_uuid")
        self._log_event("remote_command", state=state, uuid=uuid)
        if state != "started" or not uuid:
            return
        self._remote_prompts.add(uuid)
        # The phone is waiting on this turn exactly as the window waits on its
        # own, so it is opened as ours: cues, the thinking tick, and a reply
        # that is announced rather than labelled background.
        if not self._busy:
            self._injected_in_turn = False
            self._continuation_deadline = 0.0
            self._open_turn()
            self._log_event("turn_start", turn=self._turn, remote=True)

    def _note_prompt(self, msg):
        """Report the echo of a prompt, which carries the uuid that file
        rewinds are keyed by, as `Prompt`. A Remote Control prompt's echo is
        also the only place its text appears, so that one is reported as
        `RemotePrompt` too."""
        if not (isinstance(msg, UserMessage) and msg.uuid):
            return
        if isinstance(msg.content, str):
            text = msg.content
        elif all(isinstance(b, TextBlock) for b in msg.content):
            text = "\n\n".join(b.text for b in msg.content)
        else:
            # Tool results travel as user messages too.
            return
        text = text.strip()
        self.on_event(ev.Prompt(msg.uuid, text))
        if msg.uuid in self._remote_prompts:
            self._remote_prompts.discard(msg.uuid)
            self.on_event(ev.RemotePrompt(text))

    def _adopt_continuation(self, msg):
        """Recognise a turn the CLI opened for a prompt injected mid-turn, and
        re-open our turn bookkeeping to match.

        Without this, _busy is already False when that reply arrives, so every
        message of it is tagged idle and rendered as a background update: no
        reply cue, no focus move, an answer the user is never told about. The
        busy flag is also left a turn out of phase, so the next prompt's turn
        is cleared by the PREVIOUS turn's result and the mislabelling repeats.

        The signal is the start of a CLI turn arriving while not busy, inside
        the window _reader opens when a turn ends with a prompt of ours
        plausibly unanswered. An adopted turn re-arms the window on its own
        result, so a run of unfolded prompts is handled one after another.

        A wrong guess shows one background message as an ordinary reply.
        Guessing the other way swallows an answer, which is far worse.
        """
        if self._busy or not self._continuation_deadline:
            return
        # Every CLI turn opens with an init system message, written before the
        # API call (DevTools/mid_turn_query_spike.py shows it). Assistant
        # content is no signal on its own: with thinking on, the first of it
        # can come 30 s or more after init, past the window, and the whole
        # turn then reads as background work with no Stop button. Assistant
        # content still counts, in case a CLI release stops sending init.
        opens_turn = isinstance(msg, AssistantMessage) or (
            isinstance(msg, SystemMessage) and msg.subtype == "init")
        if not opens_turn:
            return
        expired = time.monotonic() > self._continuation_deadline
        self._continuation_deadline = 0.0
        if expired:
            return
        self._open_turn()
        # The adopted turn may have further unanswered prompts behind it.
        self._injected_in_turn = True
        self._log_event("turn_adopt", turn=self._turn)

    def _clear_busy_if_set(self):
        if self._busy:
            self._busy = False
            self.on_event(ev.Busy(False))
            self.on_event(ev.Status("Ready"))

    def _handle_message(self, msg, idle=False, command=None):
        """`command`: the slash command whose output or result `msg` is, if
        any (`_local_command`)."""
        # idle rides on every content event, so background output (a subagent's
        # completion notice) is labelled as such the moment it renders rather
        # than reading as an answer to the user's last question.
        if isinstance(msg, AssistantMessage) and command:
            # Its model is "<synthetic>", which must not reach
            # `ModelResolved`: it would be announced and saved as the model
            # in use.
            text = "\n\n".join(b.text for b in msg.content
                               if isinstance(b, TextBlock))
            self.on_event(ev.CommandOutput(command, text, idle))
        elif isinstance(msg, AssistantMessage):
            # The concrete model that replied ("claude-opus-4-8"), which is how
            # a family alias in the menu becomes a real version. The UI dedupes.
            # A subagent's message names the subagent's own model, often a
            # smaller one, which is not the conversation's.
            if msg.model and not msg.parent_tool_use_id:
                self.on_event(ev.ModelResolved(msg.model))
            for block in msg.content:
                if isinstance(block, TextBlock):
                    if block.text.strip():
                        self.on_event(ev.AssistantText(block.text, idle))
                elif isinstance(block, ThinkingBlock):
                    if block.thinking.strip():
                        self.on_event(ev.Thinking(block.thinking, idle))
                elif isinstance(block, ToolUseBlock):
                    # A subagent's list is its own, not the conversation's.
                    if block.name == "TodoWrite" and not msg.parent_tool_use_id:
                        self.todos = block.input.get("todos")
                    self.on_event(ev.ToolUse(block.name, block.input,
                                             block.id, idle))
        elif isinstance(msg, UserMessage):
            # Tool results arrive as a UserMessage of ToolResultBlocks.
            content = msg.content if isinstance(msg.content, list) else []
            for block in content:
                if isinstance(block, ToolResultBlock):
                    self.on_event(ev.ToolResult(block.content,
                                                bool(block.is_error), idle))
        elif isinstance(msg, SystemMessage):
            if msg.subtype in tasks.TASK_SUBTYPES:
                task_id = (msg.data or {}).get("task_id")
                if msg.subtype == "task_started" and task_id:
                    self._live_tasks.add(task_id)
                elif tasks.ended(msg.subtype, msg.data):
                    self._live_tasks.discard(task_id)
                # The raw payload, not the SDK's dataclass: is_backgrounded
                # is only in the raw one.
                self.on_event(ev.Task(msg.subtype, msg.data or {}))
                return
            if msg.subtype in ("status", "init"):
                self._note_cli_mode((msg.data or {}).get("permissionMode"))
            self.on_event(ev.System(msg.subtype, msg.data or {}))
        elif isinstance(msg, RateLimitEvent):
            # Raw, because the per-window figures exist only in the raw dict
            # (see plan_usage).
            self.on_event(ev.RateLimit(msg.rate_limit_info.raw))
        elif isinstance(msg, ResultMessage):
            self.on_event(ev.TurnResult(
                reason=msg.terminal_reason,
                is_error=msg.is_error,
                api_status=msg.api_error_status,
                errors=tuple(msg.errors or ()),
                solicited=not idle,
                command=command))

    # ---- diagnostics -----------------------------------------------------

    def _log_event(self, name, **fields):
        if self._log is not None:
            self._log.event(name, **fields)

    def _log_message(self, turn, seq, msg, idle=False, command=None):
        """Record one received message with the facts that expose a desync:
        turn and position, parent_tool_use_id (set only on subagent output),
        ids for spotting repeats, and a preview to match a stray reply to its
        prompt."""
        if self._log is None:
            return
        rec = {"turn": turn, "seq": seq, "type": type(msg).__name__}
        if idle:
            rec["idle"] = True
        if command:
            rec["command"] = command
        if isinstance(msg, AssistantMessage):
            rec["ptu"] = msg.parent_tool_use_id
            rec["mid"] = msg.message_id
            rec["uuid"] = msg.uuid
            rec["stop"] = msg.stop_reason
            rec["sid"] = msg.session_id
            rec["blocks"] = [self._block_summary(b) for b in msg.content]
        elif isinstance(msg, UserMessage):
            rec["ptu"] = msg.parent_tool_use_id
            rec["uuid"] = msg.uuid
            content = msg.content if isinstance(msg.content, list) else []
            rec["blocks"] = [self._block_summary(b) for b in content]
        elif isinstance(msg, SystemMessage):
            rec["subtype"] = msg.subtype
            data = msg.data or {}
            # init lists every tool, server and command, so only its mode is
            # kept; the rest are small enough to record whole.
            if msg.subtype == "init":
                rec["permissionMode"] = data.get("permissionMode")
            else:
                rec["data"] = data
        elif isinstance(msg, ResultMessage):
            rec["is_error"] = msg.is_error
            rec["turns"] = msg.num_turns
            rec["cost"] = msg.total_cost_usd
            rec["reason"] = msg.terminal_reason
        elif isinstance(msg, RateLimitEvent):
            rec["rate_limit"] = msg.rate_limit_info.raw
        self._log.event("msg", **rec)

    @staticmethod
    def _block_summary(block):
        if isinstance(block, TextBlock):
            t = block.text or ""
            return {"k": "text", "len": len(t), "preview": t[:120]}
        if isinstance(block, ThinkingBlock):
            return {"k": "thinking", "len": len(block.thinking or "")}
        if isinstance(block, ToolUseBlock):
            return {"k": "tool_use", "name": block.name, "id": block.id}
        if isinstance(block, ToolResultBlock):
            return {
                "k": "tool_result",
                "id": getattr(block, "tool_use_id", None),
                "err": bool(getattr(block, "is_error", False)),
            }
        return {"k": type(block).__name__}

    # ---- controls --------------------------------------------------------

    def interrupt(self):
        if self.loop and self.client and self._busy:
            asyncio.run_coroutine_threadsafe(self._apply_interrupt(), self.loop)

    async def _apply_interrupt(self):
        # Awaited, as with models: the CLI can refuse an interrupt or never
        # answer it, and the window has already said "Stopping".
        try:
            await self.client.interrupt()
        except Exception as exc:
            self._log_event("interrupt_failed", error=str(exc))
            self.on_event(ev.Error(f"Could not stop Claude: {exc}"))

    def set_permission_mode(self, mode):
        """Switch the mode. Chosen while connecting, it is sent once the CLI
        has started (`_changed_since`), as a model or an effort level is."""
        with self._choices:
            self._permission_mode = mode
            live = self._connected
            if live:
                self._mode_requests.append(mode)
        if live:
            asyncio.run_coroutine_threadsafe(
                self._apply_permission_mode(mode), self.loop
            )

    async def _apply_permission_mode(self, mode):
        """Awaited, never fired and forgotten: the CLI REFUSES some mode
        changes, and the control response is the only sign. Bypass permissions
        needs --allow-dangerously-skip-permissions at launch, and settings or
        policy can disable Bypass or Auto outright. Unread, the refusal leaves
        the window showing a mode the session is not in until the next turn's
        init quietly contradicts it.

        The refusal reports "now" only when it puts the mode back. A change
        asked for after the refused one has already replaced it, and the mode
        to go back to is the CLI's last confirmed one, not the one before the
        request, which may itself have been refused."""
        try:
            await self.client.set_permission_mode(mode)
        except Exception as exc:
            # No echo is coming for a mode the CLI never took, and a stale
            # entry here would swallow the echo of a later, real change to it.
            try:
                self._mode_requests.remove(mode)
            except ValueError:
                pass
            now = None
            if self._permission_mode == mode:
                self._permission_mode = now = self._cli_mode
            self._log_event("mode_refused", mode=mode, error=str(exc))
            self.on_event(ev.PermissionModeRefused(mode, now, str(exc)))
        else:
            self._cli_mode = mode

    def _note_cli_mode(self, mode):
        """The mode the CLI reports itself in, from a system status or init
        message. Reported as `PermissionMode` only when it moved for a reason
        of its own: the phone or claude.ai/code under Remote Control, or the
        CLI leaving plan mode once a plan is approved.

        The CLI also reports every change made through set_permission_mode, a
        moment later. Those echoes are matched off _mode_requests, or a quick
        run of Ctrl+P would be announced back one stale step at a time."""
        if not mode:
            return
        self._cli_mode = mode
        if mode in self._mode_requests:
            while self._mode_requests.popleft() != mode:
                pass
            return
        self._mode_requests.clear()
        if mode == self._permission_mode:
            return
        self._permission_mode = mode
        self.on_event(ev.PermissionMode(mode))

    def set_model(self, model):
        """Switch the model: an alias or None for the user's default. Kept for
        the next connect and applied to a live session at once."""
        with self._choices:
            self._model = model
            live = self._connected
        if live:
            asyncio.run_coroutine_threadsafe(self._apply_model(model), self.loop)

    async def _apply_model(self, model):
        # Awaited, as with permission modes: the CLI can refuse a model, and
        # its answer is the only sign before a reply arrives on the old one.
        try:
            # Sent None, the CLI goes to the account's default even when the
            # settings name a model, which is not what a launch with no
            # --model does (DevTools/default_model_probe.py).
            await self.client.set_model(model or self._configured_model)
        except Exception as exc:
            self._log_event("model_refused", model=model, error=str(exc))
            # As for a mode, a later choice stands.
            replaced = self._model != model
            if not replaced:
                self._model = self._cli_model
            self.on_event(ev.ModelRefused(model, self._model, replaced,
                                          str(exc)))
        else:
            self._cli_model = model

    def set_effort(self, level):
        """Set the effort level: "low" ... "max", or None for the CLI's own
        setting. Kept for the next connect and applied to a live session."""
        with self._choices:
            self._effort = level
            live = self._connected
        if live:
            asyncio.run_coroutine_threadsafe(self._apply_effort(level), self.loop)

    async def _control(self, request, timeout=CONTROL_TIMEOUT_S):
        """Send a control request the SDK has no public call for, and return
        the CLI's answer as a dict. The one route to the SDK's private
        sender, so a change in it, or in the CLI's answer, breaks here only.

        Raises ControlRequestFailed. A CLI too old to know the request
        refuses it as an unknown subtype, which reads as a refusal like any
        other."""
        if not self.client:
            raise ControlRequestFailed(NOT_RUNNING)
        subtype = request.get("subtype")
        try:
            answer = await asyncio.wait_for(
                self.client._query._send_control_request(request, timeout),
                timeout)
        except TimeoutError:
            self._log_event("control_timeout", subtype=subtype)
            raise ControlRequestFailed("Claude Code did not answer.") from None
        except Exception as exc:
            self._log_event("control_refused", subtype=subtype, error=str(exc))
            raise ControlRequestFailed(str(exc) or type(exc).__name__) from exc
        return answer if isinstance(answer, dict) else {}

    async def _apply_effort(self, level):
        # The SDK sets effort only as the --effort launch flag and has no
        # public call for changing it live; the CLI's apply_flag_settings
        # does. The CLI answers success even for a level it rejects, so
        # callers pass only levels from its own model list.
        try:
            await self._control({
                "subtype": "apply_flag_settings",
                "settings": {"effortLevel": level},
            })
        except ControlRequestFailed as exc:
            self.on_event(ev.Error(f"Could not change the effort level: {exc}"))

    def set_remote_control(self, enabled, name=None, reattach=None):
        """Host Remote Control in this session, or stop hosting it. A
        `_request` answered with {"enabled", "url", "bridge_id"}.

        The --remote-control launch flag does nothing under the SDK
        (DevTools/rc_spike.py); the CLI's remote_control control request does
        (DevTools/rc_control_spike.py). The connection then reports itself in
        system "bridge_state" messages.

        `reattach`: the `bridge_id` an earlier engine answered with, so the
        phone stays on the same remote session rather than gaining a new one.
        The earlier CLI archived that session when it ended, and the reattach
        unarchives it (DevTools/rc_reattach_check.py).

        Never send keep_session_on_exit: it stops the CLI archiving the
        session at all, even when hosting is switched off, and the CLI has no
        later request that archives it, so every closed window's session
        stays listed on the phone."""
        async def ask():
            request = {"subtype": "remote_control", "enabled": bool(enabled)}
            if enabled:
                if name:
                    request["name"] = name
                if reattach:
                    request["reattach_session_id"] = reattach
            # Registering with the Remote Control service is a network round
            # trip, so it keeps the SDK's own minute.
            answer = await self._control(request, timeout=60)
            self._log_event("remote_control", enabled=enabled,
                            url=answer.get("session_url"),
                            reattach=reattach,
                            bridge_id=answer.get("bridge_session_id"))
            return {"enabled": bool(enabled),
                    "url": answer.get("session_url"),
                    "bridge_id": answer.get("bridge_session_id")}
        return self._request("remote_control", ask)

    def request_context_usage(self):
        """How full the context window is, in percent: a `_request` answered
        with None when the CLI's report has no figure. A control request, so
        it is answered mid-turn too."""
        async def ask():
            usage = await self.client.get_context_usage()
            return usage.get("percentage")
        return self._request("context_usage", ask)

    def suggest_files(self, query):
        """The project's files and folders matching `query`, fuzzily, as the
        terminal's @ typeahead lists them: a `_request` answered with paths
        relative to the project, forward slashes, a folder ending in a
        separator, at most 15.

        The CLI builds its file index in the background, so for about two
        seconds after it starts every query but the empty one matches
        nothing (DevTools/file_suggestions_check.py)."""
        async def ask():
            # The CLI matches nested paths only with forward slashes.
            reply = await self._control({"subtype": "file_suggestions",
                                         "query": query.replace("\\", "/")})
            return [item["path"] for item in reply.get("suggestions", [])
                    if isinstance(item, dict) and item.get("path")]
        return self._request("file_suggestions", ask)

    def _request(self, name, ask):
        """Run `ask()` on the engine loop and return a
        concurrent.futures.Future for its result, so the answer goes to the
        caller rather than out through on_event.

        Every failure arrives as ControlRequestFailed with a sentence fit to
        show: a refusal as the CLI worded it, anything unexpected logged as
        `<name>_error` first. The future is always settled: at once when
        Claude is not running, and by `shutdown` for a request still out,
        because a stopped loop never finishes the coroutine. Callbacks added
        to it run on the engine's thread or the caller's."""
        if not (self.loop and self.client):
            return refused()
        answer = concurrent.futures.Future()
        self._requests.add(answer)
        answer.add_done_callback(self._requests.discard)

        async def run():
            try:
                _settle(answer, await ask())
            except ControlRequestFailed as exc:
                _settle(answer, error=exc)
            except Exception as exc:
                self._log_event(name + "_error", error=str(exc))
                _settle(answer, error=ControlRequestFailed(
                    str(exc) or type(exc).__name__))

        asyncio.run_coroutine_threadsafe(run(), self.loop)
        return answer

    # ---- background tasks ------------------------------------------------

    def stop_task(self, task_id):
        """Stop one task: a `_request` answered with None. Its ending
        arrives as a task message, like any other
        (DevTools/background_tasks_check.py)."""
        async def ask():
            await asyncio.wait_for(self.client.stop_task(task_id),
                                   CONTROL_TIMEOUT_S)
        return self._request("stop_task", ask)

    def task_output(self, task_id):
        """The last 8 KB a command or monitor has written, running or
        ended: a `_request` answered with {"output", "total_bytes",
        "truncated"}."""
        async def ask():
            return await self._control({"subtype": "get_task_output",
                                        "task_id": task_id})
        return self._request("task_output", ask)

    def background_foreground_tasks(self):
        """Move every command and subagent the turn is waiting on into the
        background, as Ctrl+B does here and in the terminal: a `_request`
        answered with the CLI's dict. The turn carries on and each moved
        task reports itself with an is_backgrounded patch
        (DevTools/background_tasks_check.py)."""
        async def ask():
            return await self._control({"subtype": "background_tasks"})
        return self._request("background_tasks", ask)

    # ---- MCP servers -----------------------------------------------------

    def request_mcp_status(self):
        """Every MCP server and its tools: a `_request` answered with the
        `get_mcp_status` report."""
        async def ask():
            return await asyncio.wait_for(self.client.get_mcp_status(),
                                          MCP_STATUS_TIMEOUT_S)
        return self._request("mcp_status", ask)

    def request_permission_rules(self):
        """Every permission rule the session holds, with where each came
        from, as the terminal's /permissions lists them: a `_request`
        answered with the CLI's `state` (DevTools/permission_rules_probe.py).
        The request is private and only reads."""
        async def ask():
            answer = await self._control({"subtype": "list_permission_rules"})
            return answer.get("state") or {}
        return self._request("permission_rules", ask)

    def toggle_mcp_server(self, name, enabled, just_added=False):
        """Switch a server on or off: a `_request` answered with None. The
        CLI keeps the choice for this project (`disabledMcpServers` in
        ~/.claude.json), so later sessions start with it too
        (DevTools/mcp_status_probe.py).

        `just_added`: the server was written to the config a moment ago, so
        "Server not found" is retried until the session has read it."""
        async def ask():
            loop = asyncio.get_running_loop()
            deadline = loop.time() + MCP_ADDED_WAIT_S
            while True:
                try:
                    await asyncio.wait_for(
                        self.client.toggle_mcp_server(name, enabled),
                        MCP_CHANGE_TIMEOUT_S)
                    return
                except Exception as exc:
                    if not (just_added and "Server not found" in str(exc)
                            and loop.time() < deadline):
                        raise
                await asyncio.sleep(MCP_ADDED_RETRY_S)
        return self._request("mcp_toggle", ask)

    def reconnect_mcp_server(self, name):
        """Try a server again: a `_request` answered with None once the
        attempt is over, so the status asked for next shows how it ended
        (DevTools/mcp_status_probe.py --reconnect)."""
        async def ask():
            await asyncio.wait_for(self.client.reconnect_mcp_server(name),
                                   MCP_CHANGE_TIMEOUT_S)
        return self._request("mcp_reconnect", ask)

    def sign_in_mcp_server(self, name):
        """Start signing in to a server: a `_request` answered with the CLI's
        `authUrl` and `requiresUserAction`, false when it is already signed
        in. Private request (`mcp_authenticate`,
        DevTools/mcp_sign_in_probe.py).

        The CLI leaves opening the page to its host. It listens on localhost
        for the browser to come back, then reconnects the server itself, so
        the status report shows when the sign-in is done. A server Anthropic
        hosts is refused, with an error that names claude.ai."""
        async def ask():
            return await self._control(
                {"subtype": "mcp_authenticate", "serverName": name},
                MCP_CHANGE_TIMEOUT_S)
        return self._request("mcp_sign_in", ask)

    # ---- rewind ----------------------------------------------------------

    def rewind_files(self, prompt_uuid, dry_run):
        """Put the files Claude's file tools changed back as they were when
        the prompt `prompt_uuid` was sent. With `dry_run`, change nothing and
        say what would change. A `_request` answered with the CLI's dict:
        canRewind, error, filesChanged, insertions and deletions
        (DevTools/rewind_check.py).

        Through the seam rather than the SDK's rewind_files, which neither
        offers the dry run nor returns the answer."""
        async def ask():
            request = {"subtype": "rewind_files", "user_message_id": prompt_uuid}
            if dry_run:
                request["dry_run"] = True
            return await self._control(request)
        return self._request("rewind", ask)

    def shutdown(self):
        """Stop the CLI's running tasks, disconnect the client and stop the
        loop. Returns at once; `wait_for_shutdowns` waits for it. Safe to call
        once."""
        self._log_event("shutdown")
        # Any stream-close exception from here on is expected.
        self._shutting_down = True
        self._connected = False
        for answer in list(self._requests):
            _settle(answer, error=ControlRequestFailed(STOPPED))
        if not self.loop:
            return

        async def _dc():
            try:
                if self.client:
                    await self._stop_live_tasks()
                    await self.client.disconnect()
            except Exception as exc:
                # Nobody reads this coroutine's result, and the window is
                # gone, so the log is the only record of a CLI left running.
                applog.log(f"disconnect failed: {type(exc).__name__}: {exc}",
                           name="engine")
            finally:
                self.loop.stop()

        try:
            asyncio.run_coroutine_threadsafe(_dc(), self.loop)
        except RuntimeError:
            return
        with _closing_lock:
            _closing[:] = [t for t in _closing if t.is_alive()]
            _closing.append(self._thread)

    async def _stop_live_tasks(self):
        """Stop every task the CLI is still running. The CLI exiting leaves a
        background command's shell running with no parent, ending only when
        the command does, while stopping it ends the whole process tree.
        Measured against Claude Code 2.1.310 by
        DevTools/background_close_check.py."""
        live = list(self._live_tasks)
        if not live:
            return
        self._log_event("stop_live_tasks", count=len(live))
        try:
            await asyncio.wait_for(
                asyncio.gather(*(self.client.stop_task(t) for t in live),
                               return_exceptions=True),
                TASK_STOP_TIMEOUT_S)
        except TimeoutError:
            self._log_event("stop_live_tasks_timeout")
