"""The slash commands the CLI offers an SDK session, as it lists them in its
initialize response (`get_server_info()["commands"]`). Connects to a session on
the sandbox, prints each entry's fields, and disconnects. Asks the model
nothing, so it costs nothing.

    .venv\\Scripts\\python.exe DevTools\\slash_commands_probe.py [--raw]

--raw prints the whole list as JSON instead of one line per command.
"""

import asyncio
import json
import sys

from claude_agent_sdk import ClaudeSDKClient

import _engine_session as harness


async def main(raw):
    options = harness.options()
    client = ClaudeSDKClient(options)
    await client.connect()
    try:
        info = await client.get_server_info() or {}
    finally:
        await client.disconnect()
    commands = info.get("commands") or []
    if raw:
        print(json.dumps(commands, ensure_ascii=False, indent=1))
        return
    fields = sorted({key for entry in commands for key in entry})
    print(f"{len(commands)} commands, fields: {', '.join(fields)}")
    for entry in commands:
        hint = entry.get("argumentHint") or ""
        print(f"/{entry.get('name')} {hint}".rstrip()
              + f"  --  {entry.get('description', '')}")


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    asyncio.run(main("--raw" in sys.argv[1:]))
