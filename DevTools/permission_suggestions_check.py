"""Reproduction for the rules the CLI suggests with a command's permission
request, which is why "always" to a spoken command question moves the
conversation to Auto (`voice.policy.COMMANDS`) instead of accepting one.

Confirmed against Claude Code 2.1.292:
- A PowerShell request suggests only the exact command. Bash suggests a
  prefix ("git config *"). Either is saved to the project's local settings
  unless the destination is changed to "session".
- A prefix rule, even one written for PowerShell, does not cover a compound
  command: one with ";", "&&", a pipe, "&" or "$( )" is asked about every
  time. Commands that drive a device are nearly always compound.

Runs the user's system `claude` in a throwaway folder, in Manual mode with no
user settings, prints every request with its suggestions, and accepts the
first command's suggestion.
"""

import asyncio
import tempfile

from claude_agent_sdk import (
    ClaudeSDKClient,
    PermissionResultAllow,
    ResultMessage,
)

import _engine_session as harness


PROMPT = (
    "Run each of these shell commands with your shell tool, one tool call "
    "each, in this order, even if one fails, and do not combine them:\n"
    "1. git --version\n"
    "2. git config --list --show-origin\n"
    "3. hostname\n"
    "4. git --version && hostname\n"
    "Then say done."
)

accepted = []


async def can_use_tool(tool_name, tool_input, ctx):
    command = tool_input.get("command")
    print(f"\nASKED {tool_name}: {command!r}")
    for update in ctx.suggestions:
        print(f"  suggestion: {update.to_dict()}")
    if ctx.suggestions and not accepted:
        accepted.append(command)
        print("  -> allowed, suggestions accepted")
        return PermissionResultAllow(updated_input=tool_input,
                                     updated_permissions=ctx.suggestions)
    print("  -> allowed once")
    return PermissionResultAllow(updated_input=tool_input)


async def main():
    with tempfile.TemporaryDirectory(prefix="claudio-suggestions-") as folder:
        options = harness.options(
            cwd=folder, permission_mode="default", setting_sources=[],
            can_use_tool=can_use_tool)
        async with ClaudeSDKClient(options) as client:
            await client.query(PROMPT)
            async for message in client.receive_messages():
                if isinstance(message, ResultMessage):
                    break
    print(f"\nAccepted the suggestions for {accepted!r}. Any later request "
          "for a command they cover means the rule did not hold.")


if __name__ == "__main__":
    asyncio.run(main())
