"""Whether a session that is already running sees a server added or removed
with `claude mcp add` / `claude mcp remove`, and what brings it in: prints
`get_mcp_status` for the probe server after the add, after a wait, after a
reconnect of it by name, and the same after the remove. Then a second
session, to show the add lasting. The server is a tiny stdio one of our own
(`_probe_mcp_server.py`), added at local scope on the sandbox and removed
again at the end. Asks nothing of the model.

    .venv\\Scripts\\python.exe DevTools\\mcp_add_probe.py

`--timing` instead adds six servers one after another, by `add` and
`add-json` in turn, and switches each on the moment its add returns, retrying
every half second: how long the session takes to see an added server.
"""

import asyncio
import json
import os
import subprocess
import sys
import time

from claude_agent_sdk import ClaudeSDKClient

import _engine_session as harness


NAME = "claudio-probe"
SERVER = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                      "_probe_mcp_server.py")


def options():
    return harness.options(model="haiku",
                           setting_sources=["user", "project", "local"])


def cli(*args):
    done = subprocess.run([harness.cli_path(), "mcp", *args],
                          cwd=harness.SANDBOX, capture_output=True,
                          text=True, encoding="utf-8", errors="replace")
    print(f"  claude mcp {' '.join(args[:2])}: exit {done.returncode}, "
          f"out {done.stdout.strip()!r}, err {done.stderr.strip()!r}")


async def probe_status(client, label):
    status = await client.get_mcp_status()
    mine = next((s for s in status.get("mcpServers", [])
                 if s.get("name") == NAME), None)
    if mine is None:
        print(f"  {label}: not listed")
    else:
        print(f"  {label}: {mine.get('status')}, scope {mine.get('scope')}, "
              f"{len(mine.get('tools') or [])} tools, "
              f"error {mine.get('error')!r}")


async def main():
    cli("remove", NAME, "-s", "local")
    removed = False
    # Removed however the probe ends: a server left at local scope starts in
    # every later sandbox session, the dev window's included.
    try:
        async with ClaudeSDKClient(options()) as client:
            await asyncio.sleep(3)
            await probe_status(client, "before add")
            print("ADDING")
            cli("add", "-s", "local", NAME, "--", sys.executable, SERVER)
            await probe_status(client, "just after add")
            await asyncio.sleep(5)
            await probe_status(client, "5 seconds after add")
            try:
                await client.reconnect_mcp_server(NAME)
                print("  reconnect by name answered")
            except Exception as exc:
                print(f"  reconnect by name failed: {exc}")
            await asyncio.sleep(2)
            await probe_status(client, "after reconnect")
        async with ClaudeSDKClient(options()) as client:
            await asyncio.sleep(4)
            await probe_status(client, "SECOND SESSION")
            print("REMOVING")
            cli("remove", NAME, "-s", "local")
            removed = True
            await probe_status(client, "just after remove")
            await asyncio.sleep(5)
            await probe_status(client, "5 seconds after remove")
            try:
                await client.reconnect_mcp_server(NAME)
                print("  reconnect by name answered")
            except Exception as exc:
                print(f"  reconnect by name failed: {exc}")
            await probe_status(client, "after reconnect")
    finally:
        if not removed:
            cli("remove", NAME, "-s", "local")


async def timing():
    names = [f"{NAME}-{i}" for i in range(6)]
    for name in names:
        cli("remove", name, "-s", "local")
    try:
        async with ClaudeSDKClient(options()) as client:
            await asyncio.sleep(3)
            for i, name in enumerate(names):
                if i % 2:
                    how = "add-json"
                    cli("add-json", "-s", "local", "--", name, json.dumps(
                        {"command": sys.executable, "args": [SERVER]}))
                else:
                    how = "add"
                    cli("add", "-s", "local", name, "--", sys.executable, SERVER)
                began = time.monotonic()
                for attempt in range(1, 13):
                    try:
                        await client.toggle_mcp_server(name, True)
                        print(f"  {name} ({how}): on at attempt {attempt}, "
                              f"{time.monotonic() - began:.1f}s after the add")
                        break
                    except Exception:
                        await asyncio.sleep(0.5)
                else:
                    print(f"  {name} ({how}): never found")
    finally:
        for name in names:
            cli("remove", name, "-s", "local")


if __name__ == "__main__":
    asyncio.run(timing() if "--timing" in sys.argv[1:] else main())
