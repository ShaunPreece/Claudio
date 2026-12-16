"""The background task list, fed the CLI's task messages in the shapes
Claude Code 2.1.x writes."""

import asyncio

import pytest

import engine_events as ev
import tasks
from engine import ControlRequestFailed, Engine
from helpers import Clock


def started(task_id, description="Run the tests", background=False,
            task_type="local_bash"):
    return ("task_started", {"task_id": task_id, "description": description,
                             "is_backgrounded": background,
                             "task_type": task_type})


def updated(task_id, **patch):
    return ("task_updated", {"task_id": task_id, "patch": patch})


def notified(task_id, status, summary=""):
    return ("task_notification", {"task_id": task_id, "status": status,
                                  "summary": summary, "output_file": ""})


def board_with_clock():
    clock = Clock(1000.0)
    return tasks.TaskBoard(clock), clock


def test_a_command_finishing_inside_its_turn_is_never_listed():
    board, _ = board_with_clock()
    assert board.apply(*started("a")) is None
    assert board.foreground_running()
    assert board.apply(*notified("a", "completed")) is None
    assert board.background() == []
    assert not board.foreground_running()


def test_a_background_command_is_announced_when_it_starts_and_ends():
    board, clock = board_with_clock()
    change = board.apply(*started("a", "Start the dev server", background=True))
    assert change.kind == "started" and not change.moved
    assert tasks.announcement(change) == "Background task started: Start the dev server."
    clock.now += 125
    change = board.apply(*updated("a", status="completed", end_time=1))
    assert change.kind == "ended"
    assert tasks.announcement(change) == "Background task finished: Start the dev server."
    assert board.describe(change.task) == (
        "Command: Start the dev server, finished after 2 minutes")


def test_the_second_ending_message_is_ignored_but_keeps_its_summary():
    board, _ = board_with_clock()
    board.apply(*started("a", background=True))
    assert board.apply(*updated("a", status="completed")).kind == "ended"
    assert board.apply(*notified(
        "a", "completed", 'Background command "Run the tests" completed (exit code 0)')) is None
    assert board.get("a").summary.endswith("(exit code 0)")


def test_killed_and_stopped_both_read_as_stopped():
    board, _ = board_with_clock()
    board.apply(*started("a", background=True))
    change = board.apply(*updated("a", status="killed"))
    assert change.task.state == "stopped"
    assert tasks.announcement(change) == "Background task stopped: Run the tests."


def test_a_command_moved_to_the_background_says_so():
    board, _ = board_with_clock()
    board.apply(*started("a", "Build the installer"))
    change = board.apply(*updated("a", is_backgrounded=True))
    assert change.kind == "started" and change.moved
    assert tasks.announcement(change) == "Moved to the background: Build the installer."
    assert not board.foreground_running()
    assert [t.id for t in board.background()] == ["a"]


def test_running_tasks_come_first_then_newest():
    board, clock = board_with_clock()
    for task_id in "abc":
        board.apply(*started(task_id, task_id, background=True))
        clock.now += 60
    board.apply(*notified("c", "failed"))
    assert [t.id for t in board.background()] == ["b", "a", "c"]


def test_end_of_turn_drops_a_foreground_task_that_missed_its_ending():
    board, _ = board_with_clock()
    board.apply(*started("a"))
    board.apply(*started("b", background=True))
    board.end_turn()
    assert not board.foreground_running()
    assert [t.id for t in board.background()] == ["b"]


def test_messages_for_unknown_tasks_are_ignored():
    board, _ = board_with_clock()
    assert board.apply(*notified("ghost", "completed")) is None
    assert board.apply("task_progress", {"task_id": "ghost"}) is None
    assert board.apply("task_started", {}) is None


def test_rows_name_the_kind_and_how_long_it_has_run():
    board, clock = board_with_clock()
    board.apply(*started("a", "Research the API", background=True,
                         task_type="local_agent"))
    clock.now += 3 * 3600 + 60 * 5 + 30
    task = board.get("a")
    assert board.describe(task) == "Agent: Research the API, running for 3 hours 5 minutes"
    assert not task.has_output
    assert tasks.duration(59) == "under a minute"
    assert tasks.duration(61) == "1 minute"


def test_output_loses_colour_codes_and_redrawn_progress():
    raw = "\x1b[32mPASS\x1b[0m one\n10%\r50%\r100%\r\nall done\n"
    assert tasks.plain_output({"output": raw}) == "PASS one\n100%\nall done"
    assert tasks.plain_output({"output": ""}) == "Nothing written yet."
    shortened = tasks.plain_output(
        {"output": "tail", "truncated": True, "total_bytes": 40 * 1024})
    assert shortened.startswith("The last 8 KB of 40 KB")


# ---- the engine ------------------------------------------------------------

def test_task_messages_reach_the_window_as_task_events():
    from claude_agent_sdk import SystemMessage
    seen = []
    eng = Engine(seen.append, permission_handler=None)
    data = {"type": "system", "subtype": "task_started", "task_id": "a",
            "is_backgrounded": True}
    eng._handle_message(SystemMessage(subtype="task_started", data=data))
    assert seen == [ev.Task("task_started", data)]


def test_only_the_conversations_own_replies_report_the_model():
    from claude_agent_sdk import AssistantMessage
    seen = []
    eng = Engine(seen.append, permission_handler=None)
    eng._handle_message(AssistantMessage(
        content=[], model="claude-haiku-5-5", parent_tool_use_id="toolu_1"))
    eng._handle_message(AssistantMessage(content=[], model="claude-opus-5-5"))
    assert [e for e in seen if isinstance(e, ev.ModelResolved)] == [
        ev.ModelResolved("claude-opus-5-5")]


class _StoppingClient:
    def __init__(self, hang=False):
        self.stopped, self.hang = [], hang

    async def stop_task(self, task_id):
        if self.hang:
            await asyncio.sleep(10)
        self.stopped.append(task_id)
        if task_id == "gone":
            raise Exception("No task found with ID: gone")


def engine_fed(*messages):
    from claude_agent_sdk import SystemMessage
    eng = Engine(lambda event: None, permission_handler=None)
    for subtype, data in messages:
        eng._handle_message(SystemMessage(subtype=subtype, data=data))
    return eng


def test_shutdown_stops_every_task_still_running():
    eng = engine_fed(started("a", background=True), started("b"),
                     started("c", background=True), updated("c", status="killed"),
                     started("d"), notified("d", "completed"))
    eng.client = _StoppingClient()
    asyncio.run(eng._stop_live_tasks())
    assert sorted(eng.client.stopped) == ["a", "b"]


def test_a_refused_stop_does_not_hold_up_the_others():
    eng = engine_fed(started("gone"), started("a"))
    eng.client = _StoppingClient()
    asyncio.run(eng._stop_live_tasks())
    assert sorted(eng.client.stopped) == ["a", "gone"]


def test_a_silent_cli_cannot_hold_up_shutdown(monkeypatch):
    import engine
    monkeypatch.setattr(engine, "TASK_STOP_TIMEOUT_S", 0.05)
    eng = engine_fed(started("a"))
    eng.client = _StoppingClient(hang=True)
    asyncio.run(eng._stop_live_tasks())
    assert eng.client.stopped == []


class _Query:
    def __init__(self, answer=None, error=None, hang=False):
        self.answer, self.error, self.hang = answer, error, hang
        self.sent = []

    async def _send_control_request(self, request, timeout=60.0):
        self.sent.append(request)
        if self.hang:
            await asyncio.sleep(10)
        if self.error:
            raise Exception(self.error)
        return self.answer


class _Client:
    def __init__(self, query):
        self._query = query


def run_control(query, timeout=1):
    eng = Engine(lambda event: None, permission_handler=None)
    eng.client = _Client(query)
    return asyncio.run(eng._control({"subtype": "get_task_output"}, timeout))


def test_the_control_seam_returns_the_answer():
    assert run_control(_Query(answer={"output": "x"})) == {"output": "x"}
    assert run_control(_Query(answer=None)) == {}


def test_the_control_seam_turns_a_refusal_into_a_sentence():
    with pytest.raises(ControlRequestFailed, match="Unsupported control request"):
        run_control(_Query(error="Unsupported control request subtype: get_task_output"))


def test_the_control_seam_gives_up_on_a_silent_cli():
    with pytest.raises(ControlRequestFailed, match="did not answer"):
        run_control(_Query(hang=True), timeout=0.05)
