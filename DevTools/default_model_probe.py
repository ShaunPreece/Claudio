"""Which model a session runs when Claudio's Model menu says Default.

Claude Code has two answers. A session launched with no --model runs
ANTHROPIC_MODEL, else the `model` in the settings files, else the account's
default. A running session sent set_model with no model goes to the account's
default whatever the settings say, and the "default" entry of the initialize
response's model list names that one too. So the engine reads the configured
model from the get_settings control request and sends it by name.

Launches the CLI once for each way of naming a model, side by side, and prints
the model in use at launch and after set_model(None). No prompt is sent, so it
costs nothing.

    .venv\\Scripts\\python.exe DevTools\\default_model_probe.py

Confirmed against Claude Code 2.1.357, on an account whose default is Opus 5.5:

    settings model    listed claude-opus-5-5, launch claude-haiku-5-5, None claude-opus-5-5
    settings env      listed claude-opus-5-5, launch claude-haiku-5-5, None claude-opus-5-5
    process env       listed claude-opus-5-5, launch claude-haiku-5-5, None claude-opus-5-5
    nothing named     listed claude-opus-5-5, launch claude-opus-5-5, None claude-opus-5-5
"""

import asyncio
import json

from claude_agent_sdk import ClaudeSDKClient

import _engine_session as harness


NAMED = "haiku"
# No settings files are read, so the user's own model does not take part.
CASES = {
    "settings model": {"settings": json.dumps({"model": NAMED})},
    "settings env": {"settings": json.dumps({"env": {"ANTHROPIC_MODEL": NAMED}})},
    "process env": {"env": {"ANTHROPIC_MODEL": NAMED}},
    "nothing named": {},
}
SECONDS = 50


async def model_in_use(client):
    answer = await client._query._send_control_request({"subtype": "get_settings"})
    return answer["applied"]["model"]


async def probe(name, fields):
    options = harness.options(setting_sources=[], **fields)
    async with ClaudeSDKClient(options) as client:
        info = await client.get_server_info() or {}
        listed = next((m.get("resolvedModel") for m in info.get("models", [])
                       if m.get("value") == "default"), None)
        launch = await model_in_use(client)
        await client.set_model(None)
        after = await model_in_use(client)
    return f"{name:<17} listed {listed}, launch {launch}, None {after}"


async def main():
    lines = await asyncio.wait_for(
        asyncio.gather(*(probe(*case) for case in CASES.items())), SECONDS)
    print("\n".join(lines))


asyncio.run(main())
