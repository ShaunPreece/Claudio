"""Engine._can_use_tool: an answer of ALLOW_FOR_CONVERSATION allows the tool
for the rest of the conversation, both in Claudio and as a session rule handed
to the CLI, and one question about a tool is open at a time."""

import asyncio

from engine import ALLOW_FOR_CONVERSATION, Engine


def engine_answering(*answers):
    asked = []
    queue = list(answers)

    async def handler(tool_name, _tool_input, _ctx):
        asked.append(tool_name)
        return queue.pop(0)

    return Engine(lambda *_: None, permission_handler=handler), asked


def test_always_adds_a_session_rule_and_stops_asking():
    eng, asked = engine_answering(ALLOW_FOR_CONVERSATION)

    async def run():
        first = await eng._can_use_tool("mcp__hydra__send_message", {"a": 1}, None)
        again = await eng._can_use_tool("mcp__hydra__send_message", {"a": 2}, None)
        return first, again

    first, again = asyncio.run(run())
    assert asked == ["mcp__hydra__send_message"]
    [update] = first.updated_permissions
    assert update.to_dict() == {
        "type": "addRules", "destination": "session", "behavior": "allow",
        "rules": [{"toolName": "mcp__hydra__send_message"}]}
    assert again.updated_input == {"a": 2} and not again.updated_permissions
    assert "mcp__hydra__send_message" in eng.tools_allowed_always


def test_a_plain_yes_is_remembered_for_nothing():
    eng, asked = engine_answering(True, False)

    async def run():
        await eng._can_use_tool("Write", {}, None)
        return await eng._can_use_tool("Write", {}, None)

    denied = asyncio.run(run())
    assert asked == ["Write", "Write"]
    assert denied.behavior == "deny"
    assert "Write" not in eng.tools_allowed_always


def test_parallel_requests_wait_for_the_question_ahead_of_them():
    asked = []
    answer = None

    async def handler(tool_name, _tool_input, _ctx):
        asked.append(tool_name)
        await answer
        return ALLOW_FOR_CONVERSATION if tool_name == "Edit" else True

    eng = Engine(lambda *_: None, permission_handler=handler)

    async def run():
        nonlocal answer
        answer = asyncio.get_running_loop().create_future()
        calls = [asyncio.ensure_future(eng._can_use_tool(name, {}, None))
                 for name in ("Edit", "Edit", "Bash", "Edit")]
        await asyncio.sleep(0)
        # Only one question per tool is open: the first Edit's and Bash's.
        assert asked == ["Edit", "Bash"]
        answer.set_result(None)
        return await asyncio.gather(*calls)

    results = asyncio.run(run())
    assert all(r.behavior == "allow" for r in results)
    assert asked == ["Edit", "Bash"]


def test_a_restart_on_the_same_conversation_keeps_what_was_allowed():
    kept = Engine(lambda *_: None, permission_handler=None,
                  allowed_always=frozenset({"Edit"}))
    result = asyncio.run(kept._can_use_tool("Edit", {}, None))
    assert result.behavior == "allow"
