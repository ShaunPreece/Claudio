"""Whether a second session can carry on the first one's Remote Control
session, as `RemoteControl` relies on: session A switches hosting on and
ends; session B switches it on with reattach_session_id set to A's
bridge_session_id. Prints both answers and whether the bridge ids match.

Without --keep, A is archived when it ends, so this shows whether a reattach
unarchives it. With --keep, A asks for keep_session_on_exit, which stops the
CLI archiving it at all, even when B ends.

Asks nothing of the model, but it does register with the Remote Control
service, so a "Claudio reattach check" session shows in the Claude app on the
phone while it runs. Watch the phone: B should come back in A's place, and
without --keep nothing should be left in the list once the script ends.

    .venv\\Scripts\\python.exe DevTools\\rc_reattach_check.py [--keep] [folder]
"""

import asyncio
import sys

from claude_agent_sdk import ClaudeSDKClient

import _engine_session as harness


NAME = "Claudio reattach check"
HOLD_SECONDS = 15


def options(folder):
    return harness.options(cwd=folder, model="haiku",
                           setting_sources=["user", "project", "local"])


async def host(folder, keep, reattach=None):
    request = {"subtype": "remote_control", "enabled": True, "name": NAME}
    if keep:
        request["keep_session_on_exit"] = True
    if reattach:
        request["reattach_session_id"] = reattach
    async with ClaudeSDKClient(options(folder)) as client:
        try:
            answer = await client._query._send_control_request(request, 60)
        except Exception as exc:  # the CLI's refusal arrives as an exception
            print("refused:", exc, flush=True)
            return None
        print("answer:", answer, flush=True)
        await asyncio.sleep(HOLD_SECONDS)
    return (answer or {}).get("bridge_session_id")


async def main(folder, keep):
    print("SESSION A, keep_session_on_exit:", keep, flush=True)
    first = await host(folder, keep)
    print("SESSION B, reattaching to", first, flush=True)
    second = await host(folder, keep, reattach=first)
    print("same remote session:", first is not None and first == second,
          flush=True)


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--keep"]
    asyncio.run(main(args[0] if args else harness.SANDBOX,
                     "--keep" in sys.argv[1:]))
