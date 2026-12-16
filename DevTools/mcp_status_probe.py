"""What the CLI reports about MCP servers, and what switching one off does:
prints `get_mcp_status` for a session on the sandbox, switches the named
server off, prints the status again, then opens a SECOND session to see
whether the switch outlived the first, and finally switches it back on.
Prints the sandbox's entry in ~/.claude.json before and after, which is where
a lasting switch would be written. Asks nothing of the model.

    .venv\\Scripts\\python.exe DevTools\\mcp_status_probe.py [server name]
    .venv\\Scripts\\python.exe DevTools\\mcp_status_probe.py --reconnect <name>

Measured against Claude Code 2.1.310 on 2nd November 2026, 38 servers: the
list is complete about 2 seconds after connecting, most "pending" before.
Switching off writes the name into the project's `disabledMcpServers` in
~/.claude.json, so the next session starts with it "disabled"; switching on
removes it. A reconnect answers once the attempt is over (0.3 seconds for a
local server, 0.9 for a remote one), with the server connected just after.
"""

import asyncio
import json
import os
import sys
import time

from claude_agent_sdk import ClaudeSDKClient

import _engine_session as harness


CONFIG = os.path.expanduser(r"~\.claude.json")


def options():
    return harness.options(model="haiku",
                           setting_sources=["user", "project", "local"])


def sandbox_entry():
    with open(CONFIG, encoding="utf-8") as f:
        projects = json.load(f).get("projects", {})
    for path, entry in projects.items():
        if os.path.normcase(os.path.normpath(path)) == os.path.normcase(
                harness.SANDBOX):
            return {k: v for k, v in entry.items() if "mcp" in k.lower()}
    return None


def summary(status):
    for server in status.get("mcpServers", []):
        tools = server.get("tools") or []
        rest = {k: v for k, v in server.items() if k not in ("tools", "name")}
        print(f"  {server.get('name')}: {len(tools)} tools, {rest}")
    if status.get("mcpServers"):
        first = status["mcpServers"][0]
        print("  first server whole:",
              json.dumps(first, ensure_ascii=False)[:1500])


async def settled(client, seconds=30):
    """The status once no server is pending, or after `seconds`."""
    for waited in range(seconds):
        status = await client.get_mcp_status()
        servers = status.get("mcpServers", [])
        if not any(s.get("status") == "pending" for s in servers):
            print(f"  (settled after about {waited} seconds, "
                  f"{len(servers)} servers)")
            break
        await asyncio.sleep(1)
    else:
        print(f"  (still pending after {seconds} seconds, "
              f"{len(servers)} servers)")
    return status


async def main(name):
    print("config before:", sandbox_entry())
    async with ClaudeSDKClient(options()) as client:
        print("STATUS")
        summary(await settled(client))
        if not name:
            return
        print(f"SWITCHING {name} OFF")
        await client.toggle_mcp_server(name, False)
        summary(await client.get_mcp_status())
    print("config after off:", sandbox_entry())
    async with ClaudeSDKClient(options()) as client:
        print("SECOND SESSION")
        summary(await client.get_mcp_status())
        print(f"SWITCHING {name} ON")
        await client.toggle_mcp_server(name, True)
        summary(await client.get_mcp_status())
    print("config after on:", sandbox_entry())


async def reconnect(name):
    """How long a reconnect takes to answer, and the server's status just
    after the answer."""
    async with ClaudeSDKClient(options()) as client:
        await settled(client)
        started = time.monotonic()
        await client.reconnect_mcp_server(name)
        took = time.monotonic() - started
        status = await client.get_mcp_status()
        mine = next(s for s in status["mcpServers"] if s["name"] == name)
        print(f"reconnect answered in {took:.2f}s; status then "
              f"{mine['status']}, {len(mine.get('tools') or [])} tools")


if __name__ == "__main__":
    args = sys.argv[1:]
    if args[:1] == ["--reconnect"]:
        asyncio.run(reconnect(args[1]))
    else:
        asyncio.run(main(args[0] if args else None))
