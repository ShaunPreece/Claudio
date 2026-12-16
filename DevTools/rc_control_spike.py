"""Hosts Remote Control inside an Agent SDK session, with no terminal, and prints
the raw stream so a prompt sent from the phone can be watched arriving.

Usage: rc_control_spike.py <folder> <seconds> [replay] [perm]

The `remote_control` control request turns it on and answers with session_url
and bridge_session_id; `bridge_state` system events follow ("ready",
"connected"). A prompt from the phone raises `command_lifecycle` events whose
command_uuid is the prompt's uuid in the session file. Its text reaches the
stream only with --replay-user-messages ("replay"), as a `user` message with
isReplay set. With "replay", one prompt is also sent from here, so the echo of
a local prompt can be told apart from a phone prompt by its fields.

"perm" installs a can_use_tool callback that logs the request and holds it for
PERM_HOLD seconds before denying. Answering on the phone meanwhile shows
whether a phone turn's approval reaches the phone: if it does, the CLI cancels
the held request and "[PERM] cancelled" is logged. Without "perm", every tool
call that would need approval is denied outright.
"""
import asyncio
import json
import sys

from claude_agent_sdk import ClaudeSDKClient, PermissionResultDeny

import _engine_session as harness


CWD = sys.argv[1]
HOLD = int(sys.argv[2])
REPLAY = "replay" in sys.argv[3:]
PERM = "perm" in sys.argv[3:]
PERM_HOLD = 90


def log(*a):
    print(*a, flush=True)


async def can_use_tool(name, tool_input, ctx):
    log("[PERM] asked", name, json.dumps(tool_input)[:200])
    try:
        await asyncio.sleep(PERM_HOLD)
    except asyncio.CancelledError:
        log("[PERM] cancelled, answered elsewhere")
        raise
    log("[PERM] denied after", PERM_HOLD, "s")
    return PermissionResultDeny(message="Denied by the spike.", interrupt=False)


async def main():
    extra = {"replay-user-messages": None} if REPLAY else {}
    opts = harness.options(cwd=CWD, permission_mode="default",
                           setting_sources=["user", "project", "local"],
                           extra_args=extra,
                           can_use_tool=can_use_tool if PERM else None)
    client = ClaudeSDKClient(opts)
    await client.connect()
    resp = await client._query._send_control_request(
        {"subtype": "remote_control", "enabled": True, "name": "Claudio spike"})
    log("[RESPONSE]", resp)

    async def reader():
        # The SDK's parser drops message types it does not know, such as
        # command_lifecycle, so this reads the raw dicts beneath it.
        async for raw in client._query.receive_messages():
            t, st = raw.get("type"), raw.get("subtype")
            if t == "user":
                log("[USER]", json.dumps(raw)[:1500])
            elif t in ("assistant", "result"):
                log("[RAW]", t, st)
            elif t == "system" and st in ("thinking_tokens", "background_tasks_changed"):
                pass
            else:
                log("[RAW]", t, st, json.dumps(raw)[:400])

    if REPLAY:
        await client.query("Reply with the single word OK.")
    try:
        await asyncio.wait_for(reader(), timeout=HOLD)
    except asyncio.TimeoutError:
        pass
    await client.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
