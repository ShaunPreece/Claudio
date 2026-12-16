"""What the CLI's private `list_permission_rules` answers: prints the whole
answer for a session on the sandbox, then the rule count by source. Asks
nothing of the model.

    .venv\\Scripts\\python.exe DevTools\\permission_rules_probe.py [folder]
"""

import asyncio
import json
import sys
from collections import Counter

from claude_agent_sdk import ClaudeSDKClient

import _engine_session as harness


async def main(folder, sample):
    options = harness.options(
        allowed_tools=(["Bash(npm run *)", "WebFetch(domain:example.com)"]
                       if sample else []),
        disallowed_tools=["Bash(rm *)"] if sample else [],
        cwd=folder,
        model="haiku",
        setting_sources=["user", "project", "local"],
    )
    async with ClaudeSDKClient(options) as client:
        answer = await client._query._send_control_request(
            {"subtype": "list_permission_rules"}, 30)
    print(json.dumps(answer, indent=2, ensure_ascii=False)[:6000])
    state = (answer or {}).get("state", {})
    rules = state.get("rules", [])
    print("rules by source:", Counter(r.get("source") for r in rules))
    print("rules by behaviour:", Counter(r.get("behavior") for r in rules))


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--sample"]
    asyncio.run(main(args[0] if args else harness.SANDBOX,
                     "--sample" in sys.argv))
