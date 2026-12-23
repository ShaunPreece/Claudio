"""Engine's mid-turn injection bookkeeping (`_send`, `_reader`,
`_adopt_continuation`), fed a scripted message stream through the real reader.

A prompt typed while Claude is working is written to the CLI as an injection,
and a write landing just after the CLI commits the turn is answered in a NEW
turn. `_busy` is false by then, so without `_adopt_continuation` the whole reply
is tagged idle and rendered as "Claude (background)", with no reply cue and
no focus move. The phase slip then repeats on every following turn.
"""

import asyncio
from types import SimpleNamespace

import engine as engine_mod
import engine_events as ev
from engine import Engine


# Raw stream-json, as the CLI writes it: the reader parses it itself.
def assistant(text):
    return {"type": "assistant",
            "message": {"content": [{"type": "text", "text": text}],
                        "model": "claude-opus-5"}}


def result():
    return {"type": "result", "subtype": "success", "duration_ms": 1,
            "duration_api_ms": 1, "is_error": False, "num_turns": 1,
            "session_id": "test"}


def lifecycle(state, uuid):
    return {"type": "command_lifecycle", "command_uuid": uuid, "state": state}


def echo(text, uuid):
    """A prompt replayed by --replay-user-messages."""
    return {"type": "user", "message": {"role": "user", "content": text},
            "uuid": uuid, "isReplay": True}


class FakeClient:
    """Stands in for ClaudeSDKClient. The script is a list of (action, value):
    ("msg", raw) yields it to the reader, ("send", text) calls back into the
    engine's send at that exact point in the stream, and ("wait", seconds)
    moves the clock `play` gives the engine."""

    def __init__(self, engine, script, clock):
        self.engine = engine
        self.script = script
        self.clock = clock
        self._query = SimpleNamespace(receive_messages=self._raw)

    async def query(self, text):
        pass

    async def _raw(self):
        for action, value in self.script:
            if action == "send":
                await self.engine._send(value)
            elif action == "wait":
                self.clock[0] += value
            else:
                yield value
            await asyncio.sleep(0)


def play(script, kinds=(ev.AssistantText, ev.TurnResult)):
    """Play a script through the real reader, on a clock that moves only at
    "wait", and return (type, idle) for every reply and result the engine
    emitted, and the event itself for the other types asked for."""
    seen = []
    clock = [1000.0]

    def on_event(event):
        if not isinstance(event, kinds):
            return
        if isinstance(event, ev.AssistantText):
            seen.append((ev.AssistantText, event.idle))
        elif isinstance(event, ev.TurnResult):
            seen.append((ev.TurnResult, not event.solicited))
        else:
            seen.append(event)

    eng = Engine(on_event, permission_handler=None)
    eng.client = FakeClient(eng, script, clock)
    # The engine's own name for the module, so asyncio keeps the real clock.
    real_time = engine_mod.time
    engine_mod.time = SimpleNamespace(monotonic=lambda: clock[0])
    try:
        asyncio.run(eng._reader())
    finally:
        engine_mod.time = real_time
    return seen


# An assistant message with none of its parts, which the SDK cannot parse.
UNREADABLE = {"type": "assistant", "message": {}}

TEXT, RESULT = (ev.AssistantText, False), (ev.TurnResult, False)
IDLE_TEXT, IDLE_RESULT = (ev.AssistantText, True), (ev.TurnResult, True)


def test_folded_injection_stays_solicited():
    # The common case: the CLI folds the injected prompt into the running turn
    # and one result covers both.
    assert play([
        ("send", "first"),
        ("msg", assistant("working on it")),
        ("send", "second"),
        ("msg", assistant("both answered")),
        ("msg", result()),
    ]) == [TEXT, TEXT, RESULT]


def test_unfolded_injection_is_adopted():
    # The injection lands too late to fold: the CLI ends the turn and answers
    # it in a fresh one, which must still be solicited.
    assert play([
        ("send", "first"),
        ("msg", assistant("answer to first")),
        ("send", "second"),
        ("msg", result()),
        ("msg", assistant("answer to second")),
        ("msg", result()),
    ]) == [TEXT, RESULT, TEXT, RESULT]


def test_a_message_that_cannot_be_read_does_not_end_the_session():
    heard = play([
        ("send", "first"),
        ("msg", assistant("working on it")),
        ("msg", UNREADABLE),
        ("msg", UNREADABLE),
        ("msg", assistant("the answer")),
        ("msg", result()),
        ("send", "second"),
        ("msg", assistant("answer to second")),
        ("msg", result()),
    ], kinds=(ev.AssistantText, ev.TurnResult, ev.Error))
    # Said once, however many could not be read.
    assert [type(e) for e in heard if isinstance(e, ev.Error)] == [ev.Error]
    assert [e for e in heard if not isinstance(e, ev.Error)] == [
        TEXT, TEXT, RESULT, TEXT, RESULT]


def test_a_result_that_cannot_be_read_still_ends_the_turn():
    assert play([
        ("send", "first"),
        ("msg", assistant("the answer")),
        ("msg", {"type": "result"}),
    ], kinds=(ev.Busy,)) == [ev.Busy(True), ev.Busy(False)]


def test_the_cli_stopping_is_reported_and_nothing_more_is_sent():
    events = []
    eng = Engine(events.append, permission_handler=None)
    eng.client = FakeClient(eng, [("send", "first")], [1000.0])
    eng._connected = True

    async def session():
        eng.loop = asyncio.get_running_loop()
        await eng._reader()

    asyncio.run(session())
    # After the turn's own end, so its state is the one left showing.
    assert events[-1] == ev.Stopped("")
    assert ev.Busy(False) in events
    assert eng.stopped and not eng.send("second")


def test_a_stream_that_fails_says_why():
    class Failing(FakeClient):
        async def _raw(self):
            raise OSError("the pipe is closed")
            yield  # Never reached: it makes this an async generator.

    events = []
    eng = Engine(events.append, permission_handler=None)
    eng.client = Failing(eng, [], [1000.0])
    asyncio.run(eng._reader())
    assert events == [ev.Stopped("the pipe is closed")]


def init():
    return {"type": "system", "subtype": "init", "session_id": "test"}


def test_unfolded_injection_is_adopted_at_init_when_thinking_runs_long():
    # With thinking on, the new turn's first assistant content can come after
    # the window has closed. Its init comes first, at once, and opens the turn.
    assert play([
        ("send", "first"),
        ("msg", assistant("answer to first")),
        ("send", "second"),
        ("msg", result()),
        ("msg", init()),
        ("wait", engine_mod.CONTINUATION_GRACE_SECONDS + 5),
        ("msg", assistant("answer to second")),
        ("msg", result()),
    ]) == [TEXT, RESULT, TEXT, RESULT]


def test_init_after_a_clean_turn_stays_idle():
    assert play([
        ("send", "first"),
        ("msg", assistant("answer to first")),
        ("msg", result()),
        ("msg", init()),
        ("msg", assistant("your background task finished")),
        ("msg", result()),
    ]) == [TEXT, RESULT, IDLE_TEXT, IDLE_RESULT]


def test_run_of_unfolded_injections_stays_solicited():
    # The adopted turn must arm the window again, or the second continuation
    # slips phase, and so does every turn after it.
    assert play([
        ("send", "first"),
        ("msg", assistant("answer to first")),
        ("send", "second"),
        ("send", "third"),
        ("msg", result()),
        ("msg", assistant("answer to second")),
        ("msg", result()),
        ("msg", assistant("answer to third")),
        ("msg", result()),
    ]) == [TEXT, RESULT, TEXT, RESULT, TEXT, RESULT]


def test_background_output_with_no_injection_stays_idle():
    assert play([
        ("send", "first"),
        ("msg", assistant("answer to first")),
        ("msg", result()),
        ("msg", assistant("your background task finished")),
        ("msg", result()),
    ]) == [TEXT, RESULT, IDLE_TEXT, IDLE_RESULT]


def test_expired_window_falls_back_to_idle():
    assert play([
        ("send", "first"),
        ("send", "second"),
        ("msg", assistant("both answered")),
        ("msg", result()),
        ("wait", engine_mod.CONTINUATION_GRACE_SECONDS + 5),
        ("msg", init()),
        ("msg", assistant("your background task finished")),
        ("msg", result()),
    ]) == [TEXT, RESULT, IDLE_TEXT, IDLE_RESULT]


def test_foreign_result_closing_a_silent_turn_arms_the_window():
    # Turn B runs unowned, the user types, so `_send` opens a turn of its own
    # with nothing injected. Turn B's result then closes that turn before it
    # spoke. Only "the turn ended without speaking" can arm the window here.
    assert play([
        ("send", "first"),
        ("msg", assistant("answer to first")),
        ("msg", result()),
        ("send", "second"),
        ("msg", result()),
        ("msg", assistant("answer to second")),
        ("msg", result()),
    ]) == [TEXT, RESULT, RESULT, TEXT, RESULT]


def test_turn_that_spoke_does_not_arm_the_window():
    assert play([
        ("send", "first"),
        ("msg", assistant("answer to first")),
        ("msg", result()),
        ("send", "second"),
        ("msg", assistant("answer to second")),
        ("msg", result()),
        ("msg", assistant("your background task finished")),
        ("msg", result()),
    ]) == [TEXT, RESULT, TEXT, RESULT, IDLE_TEXT, IDLE_RESULT]


def test_remote_prompt_opens_a_solicited_turn():
    # Remote Control: the CLI starts the phone's prompt with nobody here
    # having sent anything, so without the lifecycle event the whole reply
    # would read as background output.
    assert play([
        ("msg", lifecycle("queued", "p1")),
        ("msg", lifecycle("started", "p1")),
        ("msg", echo("from the phone", "p1")),
        ("msg", assistant("answer to the phone")),
        ("msg", result()),
        ("msg", lifecycle("completed", "p1")),
    ], kinds=(ev.AssistantText, ev.TurnResult, ev.RemotePrompt,
              ev.Busy)) == [
        ev.Busy(True), ev.RemotePrompt("from the phone"),
        TEXT, RESULT, ev.Busy(False),
    ]


def test_echo_of_own_prompt_is_not_remote():
    assert play([
        ("send", "typed here"),
        ("msg", echo("typed here", "local")),
        ("msg", assistant("answer")),
        ("msg", result()),
    ], kinds=(ev.AssistantText, ev.TurnResult, ev.RemotePrompt)) == [
        TEXT, RESULT]


class ConnectingClient:
    """A client whose `connect` asks the engine to send while it is still
    connecting, as a prompt typed straight after a window opens does."""

    def __init__(self, engine, refused):
        self.engine = engine
        self.refused = refused

    async def connect(self):
        self.refused.append(not self.engine.send("too soon"))
        self._query = SimpleNamespace(
            receive_messages=self._nothing,
            _handle_control_request=None)

    async def _nothing(self):
        return
        yield

    async def get_server_info(self):
        return {}


def test_a_prompt_sent_while_connecting_is_refused_not_lost(monkeypatch):
    events, refused = [], []
    eng = Engine(events.append, permission_handler=None)
    monkeypatch.setattr(eng, "_build_options",
                        lambda: SimpleNamespace(cli_path=None))
    monkeypatch.setattr(engine_mod, "ClaudeSDKClient",
                        lambda options: ConnectingClient(eng, refused))

    async def connect():
        eng.loop = asyncio.get_running_loop()
        await eng._connect()
        assert eng._reader_task is not None
        eng._reader_task.cancel()

    asyncio.run(connect())
    assert refused == [True]
    assert not any(isinstance(e, (ev.Busy, ev.Error)) for e in events)
    assert any(isinstance(e, ev.Ready) for e in events)
    assert eng._connected
    eng.loop = None             # closed by asyncio.run
    eng.shutdown()
    assert not eng._connected
