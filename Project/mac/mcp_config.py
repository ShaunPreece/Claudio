"""macOS's command lines for stdio MCP servers (`mcp_config`): shell quoting,
and every program, scripts included, starts directly."""

import shlex


def split_command(line):
    """Raises ValueError for unbalanced quotes."""
    return shlex.split(line)


def launchable(argv):
    return argv
