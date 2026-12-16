"""Does the CLI kill an MCP tool call that blocks for minutes?

Self Drive's confirmation gate blocks INSIDE a tool call until the user presses
an approval hotkey, which can be minutes on a step they want to think about. If
anything between here and the model imposes a tool-call timeout, that design is
dead and the gate has to answer immediately and poll instead.

The Python SDK has no tool timeout of its own, only a 60 second one for starting
MCP servers, so this asks the CLI directly: a tool that sleeps, and a look at
whether its result comes back.

    .venv\\Scripts\\python.exe DevTools\\selfdrive_tool_timeout_check.py 30
    .venv\\Scripts\\python.exe DevTools\\selfdrive_tool_timeout_check.py 180

Uses Haiku: this measures plumbing, not reasoning.
"""

import sys
import time

import anyio
from claude_agent_sdk import (
    create_sdk_mcp_server,
    query,
    tool,
)

import _engine_session as harness


SECONDS = int(sys.argv[1]) if len(sys.argv) > 1 else 180


@tool("slow_gate", "Waits for the user to answer, then returns.", {})
async def slow_gate(args):
    start = time.monotonic()
    print(f"  tool entered, sleeping {SECONDS}s...", flush=True)
    await anyio.sleep(SECONDS)
    waited = time.monotonic() - start
    print(f"  tool returning after {waited:.1f}s", flush=True)
    return {"content": [{"type": "text", "text": f"UNBLOCKED after {waited:.0f} seconds"}]}


async def main():
    server = create_sdk_mcp_server(name="gatecheck", tools=[slow_gate])
    options = harness.options(
        model="haiku",
        mcp_servers={"gatecheck": server},
        allowed_tools=["mcp__gatecheck__slow_gate"],
        # Not can_use_tool: that requires streaming mode, and the only tool this
        # session can reach is a sleep with no arguments.
        permission_mode="bypassPermissions",
        stderr=lambda line: print(f"  stderr: {line}", flush=True),
    )
    prompt = (
        "Call the slow_gate tool exactly once, with no arguments. When it "
        "returns, reply with its result text verbatim and nothing else."
    )
    start = time.monotonic()
    saw_result = False
    async for message in query(prompt=prompt, options=options):
        kind = type(message).__name__
        text = ""
        for block in getattr(message, "content", []) or []:
            text += getattr(block, "text", "") or ""
            if getattr(block, "content", None) and kind == "UserMessage":
                text += str(block.content)
        if text.strip():
            print(f"  {kind}: {text.strip()[:300]}", flush=True)
            if "UNBLOCKED" in text:
                saw_result = True
        if kind == "ResultMessage":
            print(f"  ResultMessage: is_error={getattr(message, 'is_error', None)}",
                  flush=True)
    elapsed = time.monotonic() - start
    print(f"\nWall time: {elapsed:.1f}s for a {SECONDS}s tool call.")
    if saw_result:
        print(f"PASS: a {SECONDS}s tool call survived. The gate may block.")
        return 0
    print(f"FAIL: the {SECONDS}s result never came back. The gate must not block.")
    return 1


if __name__ == "__main__":
    sys.exit(anyio.run(main))
