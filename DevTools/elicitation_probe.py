"""What the CLI sends a host when an MCP server asks the user for input (MCP
elicitation), and what the server receives back. Starts a session on the
sandbox with `_probe_mcp_server.py` as server `probe`, has Claude call
`ask_details` (form mode) and `open_page` (URL mode), answers each request with
the action given, prints the request and Claude's report of the tool result,
and disconnects.

    .venv\\Scripts\\python.exe DevTools\\elicitation_probe.py [accept|decline|cancel]

The Python SDK has no elicitation callback, so the answer is written by
wrapping the query's control-request handler, as `engine.Engine` does.
"""

import asyncio
import json
import os
import sys

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeSDKClient,
    TextBlock,
)

import _engine_session as harness


SERVER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_probe_mcp_server.py")
CONTENT = {"name": "Probe Person", "email": "probe@example.com", "seats": 2,
           "colour": "Blue", "newsletter": True}


async def main(action):
    options = harness.options(
        mcp_servers={"probe": {"type": "stdio", "command": sys.executable,
                               "args": [SERVER]}},
        allowed_tools=["mcp__probe__ask_details", "mcp__probe__open_page"],
        setting_sources=[],
    )
    client = ClaudeSDKClient(options)
    await client.connect()
    query = client._query
    original = query._handle_control_request

    async def handle(request):
        body = request["request"]
        if body.get("subtype") != "elicitation":
            await original(request)
            return
        print("REQUEST", json.dumps(body, indent=1))
        answer = {"action": action}
        if action == "accept" and body.get("mode", "form") == "form":
            answer["content"] = CONTENT
        await query.transport.write(json.dumps({
            "type": "control_response",
            "response": {"subtype": "success", "request_id": request["request_id"],
                         "response": answer},
        }) + "\n")

    query._handle_control_request = handle
    try:
        await client.query("Call mcp__probe__ask_details, then mcp__probe__open_page. "
                           "Report each tool's exact result text and nothing else.")
        async for message in client.receive_response():
            if isinstance(message, AssistantMessage):
                for block in message.content:
                    if isinstance(block, TextBlock):
                        print("CLAUDE", block.text)
    finally:
        await client.disconnect()


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "accept"))
