"""How the output of a typed slash command comes back through the SDK: sends each
command named on the command line (default /usage and /context) as a prompt to
a real session on the sandbox, and prints every raw message the CLI sends until
that command's result. Neither command asks the model anything.

    .venv\\Scripts\\python.exe DevTools\\slash_output_probe.py [/usage /context ...]

--mid-turn sends /usage two seconds into a reply instead, and prints only each
message's type and the fields that mark a command's output.

Measured against Claude Code 2.1.310 on 2nd November 2026: the output is an
assistant message whose model is "<synthetic>", carrying `local_command_run`
({"command", "args"}) and `local_command_source` (the text wrapped in
<local-command-stdout>), then a result with `local_command` set, num_turns 0
and no cost. No echo of the prompt arrives, even with replay-user-messages.
/usage also carries `usage_report`: the plan limits and extra usage as data.
/context is markdown with tables.
"""

import asyncio
import json
import sys

from claude_agent_sdk import ClaudeSDKClient

import _engine_session as harness


def show(raw):
    text = json.dumps(raw, ensure_ascii=False, indent=1)
    if len(text) > 6000:
        text = text[:6000] + f"\n... ({len(text)} characters in all)"
    print(text)
    print("-" * 70)


def brief(raw):
    message = raw.get("message") or {}
    content = message.get("content")
    preview = ""
    if isinstance(content, list) and content:
        block = content[0]
        preview = (block.get("text") or block.get("type") or "")[:80]
    elif isinstance(content, str):
        preview = content[:80]
    print(raw.get("type"), raw.get("subtype") or "",
          "model=" + str(message.get("model")),
          "local_command_run=" + str(raw.get("local_command_run")),
          "local_command=" + str(raw.get("local_command")),
          repr(preview))


def options():
    return harness.options(
        model="haiku",
        setting_sources=["user", "project", "local"],
        extra_args={"replay-user-messages": None},
    )


async def in_turn(commands):
    async with ClaudeSDKClient(options()) as client:
        for command in commands:
            print("=" * 70)
            print("SENT", command)
            print("=" * 70)
            await client.query(command)
            async for raw in client._query.receive_messages():
                if raw.get("type") == "stream_event":
                    continue
                show(raw)
                if raw.get("type") == "result":
                    break


async def mid_turn():
    async with ClaudeSDKClient(options()) as client:
        await client.query("Write about 300 words on the history of the "
                           "telephone. Do not use any tools.")

        async def later():
            await asyncio.sleep(2)
            print(">>> SENT /usage")
            await client.query("/usage")

        asyncio.create_task(later())
        results = 0
        async for raw in client._query.receive_messages():
            if raw.get("type") in ("stream_event", "rate_limit_event"):
                continue
            brief(raw)
            if raw.get("type") == "result":
                results += 1
                if results == 2:
                    break


if __name__ == "__main__":
    args = sys.argv[1:]
    if args == ["--mid-turn"]:
        asyncio.run(mid_turn())
    else:
        asyncio.run(in_turn(args or ["/usage", "/context"]))
