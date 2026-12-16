"""What the CLI answers to the private `mcp_authenticate` control request, for
each kind of server that needs signing in: a claude.ai connector and any
other (a plugin's or the user's own HTTP server). Starts a session on the
sandbox, lists the servers needing a sign-in, asks to sign in to the first of
each kind, prints the answers, and disconnects. Opens no browser, so nothing
is signed in to; the CLI's wait for the browser ends with the session.

    .venv\\Scripts\\python.exe DevTools\\mcp_sign_in_probe.py [server name ...]

Names on the command line are asked about instead.
"""

import asyncio
import json
import sys

from claude_agent_sdk import ClaudeSDKClient

import _engine_session as harness


async def main(names):
    options = harness.options()
    client = ClaudeSDKClient(options)
    await client.connect()
    try:
        status = await client.get_mcp_status()
        waiting = [s for s in status.get("mcpServers", [])
                   if s.get("status") == "needs-auth"]
        print(f"{len(waiting)} servers need signing in")
        for server in waiting:
            print(f"  {server['name']}  type={server.get('config', {}).get('type')}"
                  f"  scope={server.get('scope')}")
        if not names:
            connector = next((s["name"] for s in waiting
                              if s.get("scope") == "claudeai"), None)
            other = next((s["name"] for s in waiting
                          if s.get("scope") != "claudeai"), None)
            names = [n for n in (connector, other) if n]
        for name in names:
            print(f"\nmcp_authenticate {name}")
            try:
                answer = await client._query._send_control_request(
                    {"subtype": "mcp_authenticate", "serverName": name}, 30)
                print(json.dumps(answer, indent=1))
            except Exception as exc:
                print(f"  refused: {exc}")
    finally:
        await client.disconnect()


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    asyncio.run(main(sys.argv[1:]))
