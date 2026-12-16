"""Adding and removing MCP servers with `claude mcp add`, `claude mcp add-json`
and `claude mcp remove`, which write the user's own config. No wx.

A running session never reads that config again, so the two land
differently (DevTools/mcp_add_probe.py):
- An added server joins the conversation once it is switched on by name
  (`toggle_mcp_server(name, True)`), which also clears an "off" left over
  for that name in this project. The session sees the add only after a
  second or two, so the switch-on retries until it does
  (`Engine.toggle_mcp_server`).
- A removed server stays connected, tools and all, until the conversation
  ends; reconnecting or switching it on then fails with "Server not found".
  Switching it off first would disconnect it now, but writes the name into
  the project's `disabledMcpServers`, which `remove` never clears, so a
  server added later under that name, from a terminal, would start off.
"""

import json
import re
import subprocess
import sys
from dataclasses import dataclass

import updater
from system_names import COMPUTER
from terminal_text import without_escapes


# The platform supplies:
#   - `split_command(line)`: a command line typed as in a terminal, split
#     into arguments. Raises OSError or ValueError when it cannot be read.
#   - `launchable(argv)`: `argv` as Claude Code must start it.
if sys.platform == "win32":
    from win.mcp_config import launchable, split_command
elif sys.platform == "darwin":
    from mac.mcp_config import launchable, split_command
else:
    raise ImportError(f"No command lines for {sys.platform}: the Windows "
                      "ones are win/mcp_config.py")


# (CLI scope, what the dialog calls it), in the order offered. "local" is
# the CLI's own default.
SCOPES = (
    ("local", "This project only"),
    ("user", "All my projects"),
    ("project", "This project, shared in its .mcp.json file"),
)

# (CLI transport, what the dialog calls it).
KINDS = (
    ("stdio", f"A program on this {COMPUTER}"),
    ("http", "A web address"),
    ("sse", "A web address using SSE, for older servers"),
)

# The CLI's own rule, which it words as "Names can only contain letters,
# numbers, hyphens, and underscores".
_NAME = re.compile(r"^[A-Za-z0-9_-]+$")
_NAME_RULE = ("A name can only have letters, numbers, hyphens and "
              "underscores, with no spaces.")
_ENV_KEY = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

CLI_TIMEOUT_S = 30


@dataclass(frozen=True)
class Spec:
    """A server to add, as typed into the Add server dialog."""
    name: str
    kind: str       # a KINDS transport
    target: str     # the command line, or the address
    extras: str     # environment variables or headers, one per line
    scope: str      # a SCOPES scope


@dataclass(frozen=True)
class Problem:
    """Why a Spec cannot be added: a sentence, and the field it is about."""
    field: str      # "name", "target", "extras" or "json"
    message: str


def command_argv(line):
    """The program and its arguments for a stdio server, as Claude Code
    must start it."""
    return launchable(split_command(line))


def _extras(spec):
    """The extra lines as (flag, value) pairs, or a Problem."""
    pairs = []
    lines = [line.strip() for line in spec.extras.splitlines()]
    for number, line in enumerate(lines, 1):
        if not line:
            continue
        if spec.kind == "stdio":
            key, equals, value = line.partition("=")
            if not equals or not _ENV_KEY.match(key.strip()):
                return Problem("extras", (
                    f"Line {number} of the environment variables is not "
                    f"NAME=value, with a name of letters, numbers and "
                    f"underscores."))
            pairs.append(("-e", f"{key.strip()}={value}"))
        else:
            name, colon, value = line.partition(":")
            if not colon or not name.strip() or " " in name.strip():
                return Problem("extras", (
                    f"Line {number} of the headers is not Name: value."))
            pairs.append(("-H", f"{name.strip()}: {value.strip()}"))
    return pairs


def problem(spec):
    """Why `spec` cannot be added, or None."""
    name = spec.name.strip()
    if not name:
        return Problem("name", "Type a name for the server.")
    if not _NAME.match(name):
        return Problem("name", _NAME_RULE)
    target = spec.target.strip()
    if spec.kind == "stdio":
        if not target:
            return Problem("target", "Type the command that starts the server.")
        try:
            split_command(target)
        except (OSError, ValueError):
            return Problem("target", "The command could not be read. Check "
                                     "its quotation marks.")
    elif not re.match(r"^https?://\S+$", target, re.IGNORECASE):
        return Problem("target", (
            "The address has to start with https:// or http://, with no "
            "spaces."))
    extras = _extras(spec)
    return extras if isinstance(extras, Problem) else None


def add_args(spec):
    """The `claude` arguments that add `spec`, which `problem` has passed.
    Options come before `--`: -e and -H each take any number of values, so
    after one of them the name would be read as another value."""
    args = ["mcp", "add", "-s", spec.scope, "-t", spec.kind]
    for flag, value in _extras(spec):
        args += [flag, value]
    args.append("--")
    args.append(spec.name.strip())
    if spec.kind == "stdio":
        args += command_argv(spec.target.strip())
    else:
        args.append(spec.target.strip())
    return args


def servers_from_json(text, name=""):
    """The servers in JSON pasted from a server's instructions, as (name,
    config) pairs ready for `claude mcp add-json`, or a Problem.

    Instructions give one of three shapes: Claude Desktop's {"mcpServers":
    {name: config}} (VS Code's "servers" is the same), a bare {name: config},
    or one server's config with no name, which takes `name`. A typed `name`
    also renames a single named server."""
    try:
        data = json.loads(text)
    except ValueError as exc:
        line = f" on line {exc.lineno}" if hasattr(exc, "lineno") else ""
        return Problem("json", f"That is not JSON the dialog can read{line}. "
                               "Check it was copied whole, from the first "
                               "brace to the last.")
    if isinstance(data, dict) and isinstance(data.get("mcp"), dict):
        data = data["mcp"]
    if not isinstance(data, dict):
        return Problem("json", _NO_SERVER)
    for key in ("mcpServers", "servers"):
        if isinstance(data.get(key), dict):
            data = data[key]
            break
    if _is_config(data):
        if not name.strip():
            return Problem("name", (
                "This JSON is one server's settings, without its name. Type "
                "a name for it."))
        pairs = [(name.strip(), data)]
    else:
        pairs = [(key, value) for key, value in data.items()
                 if _is_config(value)]
        if not pairs:
            return Problem("json", _NO_SERVER)
        if name.strip() and len(pairs) == 1:
            pairs = [(name.strip(), pairs[0][1])]
    for server_name, _config in pairs:
        if _NAME.match(server_name):
            continue
        if server_name == name.strip():
            return Problem("name", _NAME_RULE)
        if len(pairs) == 1:
            return Problem("name", (
                f"The JSON calls the server {server_name}. {_NAME_RULE} Type "
                f"a name to use instead."))
        return Problem("json", (
            f"The JSON calls one server {server_name}. {_NAME_RULE} Paste "
            f"that server on its own and type a name for it."))
    return [(server_name, _for_cli(config)) for server_name, config in pairs]


_NO_SERVER = ("There is no MCP server in that JSON. A server's settings have a "
              "command, or a url.")


def _is_config(value):
    return isinstance(value, dict) and any(
        isinstance(value.get(key), str) for key in ("command", "url", "serverUrl"))


def _for_cli(config):
    """`config` as `claude mcp add-json` takes it. The CLI refuses an address
    with no type, which is how most instructions write one; an address
    ending in /sse is the older SSE kind. The program is made `launchable`."""
    config = dict(config)
    if "serverUrl" in config and "url" not in config:
        config["url"] = config.pop("serverUrl")
    if "url" in config and "type" not in config:
        path = config["url"].split("?", 1)[0].rstrip("/")
        config["type"] = "sse" if path.lower().endswith("/sse") else "http"
    command = config.get("command")
    if isinstance(command, str) and config.get("type", "stdio") == "stdio":
        args = config.get("args")
        given = [command, *(args if isinstance(args, list) else [])]
        argv = launchable(given)
        if argv != given:
            config["command"], config["args"] = argv[0], argv[1:]
    return config


def add_json_args(name, config, scope):
    return ["mcp", "add-json", "-s", scope, "--", name, json.dumps(config)]


def remove_args(name, scope):
    return ["mcp", "remove", "-s", scope, "--", name]


class ChangeFailed(Exception):
    """A `claude mcp add` or `remove` that failed, worded by `run`."""


def run(args, cwd):
    """Run `claude <args>` in the project folder, which is the project a
    local or project scope means. The error as a sentence, or None."""
    try:
        done = updater.run_cli(args, cwd=cwd, timeout=CLI_TIMEOUT_S)
    except FileNotFoundError:
        return f"Claude Code is not installed on this {COMPUTER}."
    except subprocess.TimeoutExpired:
        return "Claude Code did not answer."
    except (OSError, subprocess.SubprocessError) as exc:
        return f"Could not run Claude Code. {exc}"
    if done.returncode == 0:
        return None
    return _clean(done.stderr) or _clean(done.stdout) or (
        f"Claude Code stopped with code {done.returncode}.")


def _clean(text):
    text = without_escapes(text)
    return " ".join(text.split())
