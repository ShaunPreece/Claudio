"""Reproduction for Claude's to-do list in an SDK session (`todo_list.py`).

Confirmed against Claude Code 2.1.317:
- An SDK session has no to-do tools unless CLAUDE_CODE_ENABLE_TODO_TOOLS is
  set (the terminal has them always), so `Engine._build_options` sets it.
- With it set, the tools are TaskCreate and TaskUpdate (plus TaskGet and
  TaskList), and the list is one JSON file per task in
  `<config dir>/tasks/<session id>/`.

Runs the user's system `claude` in a throwaway folder on Haiku, asks for a
three-item list with two status changes, prints each tool call and then the
task files the session left.
"""

import asyncio
import json
import sys
import tempfile

from claude_agent_sdk import (
    AssistantMessage,
    ClaudeSDKClient,
    ResultMessage,
    SystemMessage,
    ToolUseBlock,
)

import _engine_session as harness  # first: puts Project on the path
import engine
import todo_list


PROMPT = ("Use your task or todo list tool to record three tasks: alpha, beta, "
          "gamma. Then mark alpha completed and beta in progress. Do nothing "
          "else and reply 'done'.")


async def main(enabled=True):
    with tempfile.TemporaryDirectory(prefix="claudio-todo-") as folder:
        session_id = await run(folder, enabled)
    print("\nThe list as Claudio reads it:")
    print(todo_list.describe(todo_list.read_tasks(session_id)))


async def run(folder, enabled):
    """One turn that should build a to-do list; returns its session id."""
    options = harness.options(
        cwd=folder, model="haiku",
        permission_mode="bypassPermissions", setting_sources=[],
        env={engine.TODO_TOOLS_SWITCH: "1"} if enabled else {})
    session_id = None
    async with ClaudeSDKClient(options) as client:
        await client.query(PROMPT)
        async for message in client.receive_messages():
            if isinstance(message, SystemMessage) and message.subtype == "init":
                session_id = message.data.get("session_id")
                tools = message.data.get("tools", [])
                print("To-do tools offered:",
                      [t for t in tools if t.startswith(("Task", "Todo"))])
            elif isinstance(message, AssistantMessage):
                for block in message.content:
                    if isinstance(block, ToolUseBlock):
                        print("Called", block.name, json.dumps(block.input))
            elif isinstance(message, ResultMessage):
                break
    return session_id


if __name__ == "__main__":
    asyncio.run(main(enabled="--off" not in sys.argv))
