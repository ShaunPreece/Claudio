"""Reproduction for the CLI's mid-turn injection behaviour: it accepts a second
query() while the first is still streaming, and USUALLY folds the answer into
the running turn under a single ResultMessage.

KEEP THIS. engine.py's _send cites it for exactly that finding, and the turn
accounting depends on it. Re-run it if the CLI's behaviour ever appears to have
changed, because the "usually" is what _adopt_continuation exists to cover.

The SDK's query() only writes a JSON line to the CLI's stdin, with no busy
check, so nothing in the SDK blocks a second send; the question is what the
`claude` CLI does with it.

Runs with bypassPermissions, so a Bash tool call never waits on an approval
nothing here can answer. Asks Turn A to do something that takes a few real
seconds (a Bash sleep), then sends B, C and D at points during it, before
Turn A's ResultMessage arrives. A single persistent reader, like engine.py's
`_reader`, logs every message with a monotonic timestamp and a short preview,
so the interleaving is shown in the order received.

Disconnects about half a minute after Turn A is sent. It writes nothing to the
real project, does not touch the running app, and deletes its scratch folder.
"""
import asyncio
import contextlib
import os
import tempfile
import time

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeSDKClient,
    ResultMessage,
    SystemMessage,
    TextBlock,
    ThinkingBlock,
    ToolResultBlock,
    ToolUseBlock,
    UserMessage,
)

import _engine_session as harness


t0 = None
def rel():
    return round(time.monotonic() - t0, 3)

def preview_of(msg):
    if isinstance(msg, AssistantMessage):
        parts = []
        for b in msg.content:
            if isinstance(b, TextBlock):
                parts.append(f"text:{b.text[:80]!r}")
            elif isinstance(b, ThinkingBlock):
                parts.append(f"thinking:{b.thinking[:40]!r}")
            elif isinstance(b, ToolUseBlock):
                parts.append(f"tool_use:{b.name}({b.input})")
        return "AssistantMessage " + " | ".join(parts)
    if isinstance(msg, UserMessage):
        parts = []
        content = msg.content if isinstance(msg.content, list) else []
        for b in content:
            if isinstance(b, ToolResultBlock):
                c = b.content
                s = c if isinstance(c, str) else str(c)
                parts.append(f"tool_result:{s[:80]!r}")
        return "UserMessage " + " | ".join(parts) if parts else "UserMessage (echo)"
    if isinstance(msg, SystemMessage):
        return f"SystemMessage subtype={msg.subtype}"
    if isinstance(msg, ResultMessage):
        return f"ResultMessage turns={msg.num_turns} is_error={msg.is_error}"
    return repr(msg)[:120]

async def reader(client, log):
    async for msg in client.receive_messages():
        line = f"[{rel():>7}] {preview_of(msg)}"
        print(line, flush=True)
        log.append(line)
        if isinstance(msg, ResultMessage):
            log.append(f"[{rel():>7}] --- ResultMessage boundary ---")

def scratch_folder():
    """A throwaway folder, never a real project: the spike lets Claude run
    Bash with permissions bypassed. CLAUDE_START_DIR names a sandbox of your
    own instead, which is kept."""
    own = os.environ.get("CLAUDE_START_DIR")
    if own:
        return contextlib.nullcontext(own)
    return tempfile.TemporaryDirectory(prefix="claudio-spike-")


async def main():
    with scratch_folder() as folder:
        await spike(folder)


async def spike(folder):
    global t0
    opts = harness.options(
        cwd=folder,
        permission_mode="bypassPermissions",
        setting_sources=[],
        include_partial_messages=False,
    )
    client = ClaudeSDKClient(opts)
    print("[SPIKE] connecting...", flush=True)
    await client.connect()
    t0 = time.monotonic()
    log = []

    reader_task = asyncio.create_task(reader(client, log))

    print(f"[{rel():>7}] sending TURN A", flush=True)
    await client.query(
        "Run the bash command 'sleep 8' (no other tools), then reply with "
        "exactly: DONE-A"
    )

    # Stack several injections at different points of the in-flight turn:
    # B and C while the tool call is still running, D deliberately late (after
    # the tool has been going a while) to see if there is a cutoff point past
    # which an injected message slips to the NEXT turn instead.
    await asyncio.sleep(1.5)
    print(f"[{rel():>7}] inject B (early, mid-sleep)", flush=True)
    await client.query("What is 2 + 2? Reply with exactly: DONE-B <answer>")

    await asyncio.sleep(1.5)
    print(f"[{rel():>7}] inject C (second stacked)", flush=True)
    await client.query("What is 3 + 3? Reply with exactly: DONE-C <answer>")

    await asyncio.sleep(3.0)
    print(f"[{rel():>7}] inject D (late in the turn)", flush=True)
    await client.query("What is 4 + 4? Reply with exactly: DONE-D <answer>")

    await asyncio.sleep(20)

    reader_task.cancel()
    try:
        await reader_task
    except asyncio.CancelledError:
        pass

    await client.disconnect()
    print("\n[SPIKE] ---- full ordered log ----")
    for line in log:
        print(line)

if __name__ == "__main__":
    asyncio.run(main())
