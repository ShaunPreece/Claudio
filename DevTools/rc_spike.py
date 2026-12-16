"""Evidence for a NEGATIVE result: the Agent SDK's stream-json session does not
enable Remote Control via extra_args={"remote-control": None}. The pairing URL
and QR are drawn by the interactive terminal UI and never reach stream-json.

This covers the launch flag only. A `remote_control` control request
({"subtype": "remote_control", "enabled": True}) DOES enable it over stream-json,
answering with session_url and bridge_session_id.

KEEP THIS. Engine.set_remote_control cites it for why Remote Control is
switched on by control request rather than launch flag. A negative result is the
kind that gets re-attempted, so the reproduction is worth more than the disk
space.

Runs the app's Claude Code with the engine's setting sources and default
permission mode, plus the RC flag. Captures:
  - every stderr line (where any RC pairing text or error would print)
  - every SystemMessage subtype+data (where a structured RC URL might arrive)
  - assistant text (to confirm the session still works as a normal SDK session)

Self-limits to about 20 seconds (RC_SPIKE_HOLD extends it), disconnects and
prints a summary. No pairing is performed, so nothing can drive the session
even if one is registered.
"""
import asyncio
import os
from pathlib import Path

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeSDKClient,
    ResultMessage,
    SystemMessage,
    TextBlock,
)

import _engine_session as harness


# The repo root, so the spike runs from any clone. Override with CLAUDE_START_DIR.
CWD = os.environ.get("CLAUDE_START_DIR") or str(Path(__file__).resolve().parent.parent)

stderr_lines = []
def on_stderr(line):
    stderr_lines.append(line)
    print(f"[STDERR] {line}", flush=True)

async def main():
    opts = harness.options(
        cwd=CWD,
        permission_mode="default",
        setting_sources=["user", "project", "local"],
        include_partial_messages=False,
        stderr=on_stderr,
        extra_args={"remote-control": None},  # <-- the thing under test
    )
    client = ClaudeSDKClient(opts)
    print("[SPIKE] connecting with --remote-control ...", flush=True)
    try:
        await client.connect()
    except Exception as exc:
        print(f"[SPIKE] connect FAILED: {type(exc).__name__}: {exc}", flush=True)
        return
    print("[SPIKE] connected. Draining early messages for 6s (RC URL may appear here)...", flush=True)

    saw_system = []
    async def drain(seconds):
        async def _reader():
            async for msg in client.receive_messages():
                if isinstance(msg, SystemMessage):
                    saw_system.append((msg.subtype, msg.data))
                    print(f"[SYSTEM] subtype={msg.subtype} data={msg.data}", flush=True)
                elif isinstance(msg, AssistantMessage):
                    for b in msg.content:
                        if isinstance(b, TextBlock) and b.text.strip():
                            print(f"[ASSISTANT] {b.text.strip()[:200]}", flush=True)
                elif isinstance(msg, ResultMessage):
                    print(f"[RESULT] is_error={msg.is_error} turns={msg.num_turns}", flush=True)
        try:
            await asyncio.wait_for(_reader(), timeout=seconds)
        except asyncio.TimeoutError:
            pass
        except Exception as exc:
            print(f"[SPIKE] reader stopped: {type(exc).__name__}: {exc}", flush=True)

    await drain(6)
    print("[SPIKE] sending a trivial query...", flush=True)
    try:
        await client.query("Reply with exactly one word: hello")
        # RC_SPIKE_HOLD keeps the session up long enough to look for it in the
        # phone app's Code tab.
        await drain(int(os.environ.get("RC_SPIKE_HOLD", "14")))
    except Exception as exc:
        print(f"[SPIKE] query FAILED: {type(exc).__name__}: {exc}", flush=True)

    print("[SPIKE] disconnecting...", flush=True)
    try:
        await client.disconnect()
    except Exception as exc:
        print(f"[SPIKE] disconnect FAILED: {type(exc).__name__}: {exc}",
              flush=True)

    print("\n===== SUMMARY =====", flush=True)
    print(f"stderr lines captured: {len(stderr_lines)}", flush=True)
    joined = "\n".join(stderr_lines)
    for kw in ("remote", "claude.ai/code", "http", "QR", "disabled", "policy",
               "not yet enabled", "eligibility", "subscription", "trusted"):
        if kw.lower() in joined.lower():
            print(f"  stderr MENTIONS '{kw}'", flush=True)
    print(f"system message subtypes seen: {[s for s,_ in saw_system]}", flush=True)

if __name__ == "__main__":
    asyncio.run(main())
