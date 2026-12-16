"""Usage details and Context details: the slash command's output reaching a
dialog rather than the conversation, and that output made readable. Then the
context figure, for the status bar and Ctrl+U.

The message shapes are the CLI's own.
"""

import concurrent.futures

import pytest
from claude_agent_sdk import AssistantMessage, ResultMessage, TextBlock

import engine
import engine_events as ev
import history
from chat import command_output
from engine import Engine


wx = pytest.importorskip("wx")

from ui import usage as usage_module  # noqa: E402
from ui.usage import Usage  # noqa: E402


# ---- the text --------------------------------------------------------------

CONTEXT = """## Context Usage

**Model:** claude-haiku-5-5
**Tokens:** 28.1k / 1m (3%)

### Estimated usage by category

| Category | Tokens | Percentage |
|----------|--------|------------|
| System prompt | 142 | 0.0% |
| Free space | 938.9k | 93.9% |

### Skills

| Skill | Source | Tokens |
|-------|--------|--------|
| dataviz | Built-in | ~480 |"""


def test_each_table_row_is_one_line_led_by_its_first_cell():
    text = command_output.readable(CONTEXT)
    assert "System prompt: Tokens 142, Percentage 0.0%" in text
    assert "dataviz: Source Built-in, Tokens about 480" in text
    assert "|" not in text and "*" not in text


def test_the_title_heading_is_left_to_the_dialog():
    text = command_output.readable(CONTEXT)
    assert text.startswith("Model: claude-haiku-5-5\nTokens: 28.1k / 1m (3%)")
    assert "Context Usage" not in text


def test_terminal_symbols_are_spoken_as_words():
    text = command_output.readable(
        "Last 24h · 1744 requests\n  77% of your usage was at >150k context\n"
        "Approximate — does not include claude.ai")
    assert text == ("Last 24h, 1744 requests\n"
                    "  77% of your usage was at over 150k context\n"
                    "Approximate, does not include claude.ai")


def test_a_table_with_no_rows_keeps_its_headers_and_a_pipe_in_prose_stays():
    assert command_output.readable("| Tool | Tokens |\n|---|---|") == "Tool, Tokens"
    assert command_output.readable("Pipe it: git log | head\n---\nNext.") == (
        "Pipe it: git log | head\nNext.")


# ---- the engine ------------------------------------------------------------

def test_the_command_is_read_from_the_raw_message():
    assert engine._local_command(
        {"local_command_run": {"command": "usage", "args": ""}}) == "usage"
    assert engine._local_command({"local_command": "context"}) == "context"
    assert engine._local_command({"type": "assistant"}) is None


def heard(msg, command):
    seen = []
    eng = Engine(seen.append, permission_handler=None)
    eng._handle_message(msg, command=command)
    return seen


def test_command_output_is_not_a_reply_and_names_no_model():
    msg = AssistantMessage(content=[TextBlock(text="Current session: 20% used")],
                           model="<synthetic>")
    assert heard(msg, "usage") == [
        ev.CommandOutput("usage", "Current session: 20% used")]


def test_the_result_names_its_command():
    msg = ResultMessage(subtype="success", duration_ms=1, duration_api_ms=0,
                        is_error=False, num_turns=0, session_id="s")
    [result] = heard(msg, "context")
    assert isinstance(result, ev.TurnResult) and result.command == "context"


# ---- a resumed conversation ------------------------------------------------

def test_a_resumed_command_reads_as_it_was_typed():
    class Stored:
        message = {"role": "user", "content": (
            "<command-name>/context</command-name>\n"
            "            <command-message>context</command-message>\n"
            "            <command-args>all</command-args>")}

    assert history.format_session_messages([Stored()]) == [("You", "/context all")]


# ---- the menu items --------------------------------------------------------

class FakeTranscript:
    def __init__(self):
        self.said = []

    def announce(self, text):
        self.said.append(text)


class FakeEngine:
    def __init__(self):
        self.busy = False
        self.sent = []

    def is_busy(self):
        return self.busy

    def send(self, text):
        self.sent.append(text)
        return True


class FakeFrame:
    def __init__(self):
        self.transcript = FakeTranscript()
        self.engine = FakeEngine()

    def _can_send_now(self):
        return True


@pytest.fixture
def shown(monkeypatch):
    calls = []
    monkeypatch.setattr(usage_module.wx, "CallAfter",
                        lambda fn, *args: calls.append(args))
    return calls


def output(command, text="report", idle=False):
    return ev.CommandOutput(command, text, idle)


def test_details_go_at_once_and_open_after_the_turn(shown):
    frame = FakeFrame()
    usage = Usage(frame)
    usage.details("usage")
    assert frame.engine.sent == ["/usage"]
    assert usage.take_output(output("usage"))
    assert usage.take_result(ev.TurnResult(command="usage"))
    assert shown == []
    usage.turn_ended()
    assert shown == [("usage", "report")]


def test_details_chosen_mid_turn_wait_for_claude(shown):
    frame = FakeFrame()
    frame.engine.busy = True
    usage = Usage(frame)
    usage.details("context")
    assert frame.engine.sent == []
    assert frame.transcript.said == ["Context details will open when Claude is free."]
    frame.engine.busy = False
    usage.send_waiting()
    assert frame.engine.sent == ["/context"]


def test_a_typed_command_and_other_turns_are_left_to_the_conversation(shown):
    usage = Usage(FakeFrame())
    assert not usage.take_output(output("usage"))
    assert not usage.take_result(ev.TurnResult(command="usage"))
    usage.details("usage")
    assert not usage.take_output(output("context"))
    assert not usage.take_output(output("usage", idle=True))
    assert not usage.take_result(ev.TurnResult())


def test_a_command_that_printed_nothing_says_so(shown):
    frame = FakeFrame()
    usage = Usage(frame)
    usage.details("usage")
    usage.turn_ended()
    assert shown == []
    assert frame.transcript.said[-1] == "Could not get usage details."


def test_a_new_engine_forgets_the_command_sent_to_the_old_one(shown):
    frame = FakeFrame()
    usage = Usage(frame)
    usage.details("usage")
    usage.engine_replaced()
    usage.turn_ended()
    assert shown == [] and frame.transcript.said == ["Getting usage details."]


# ---- the context figure ----------------------------------------------------


class ContextEngine(FakeEngine):
    """Hands out an unsettled answer per context request."""

    def __init__(self):
        super().__init__()
        self.answers = []

    def request_context_usage(self):
        self.answers.append(concurrent.futures.Future())
        return self.answers[-1]


class ContextFrame(FakeFrame):
    def __init__(self):
        super().__init__()
        self.engine = ContextEngine()
        self.refreshed = 0

    def refresh_status_fields(self):
        self.refreshed += 1


def test_the_engine_answers_with_the_clis_percentage(running_engine):
    class Client:
        async def get_context_usage(self):
            return {"percentage": 12.5, "totalTokens": 125000}

    running_engine.client = Client()
    assert running_engine.request_context_usage().result(5) == 12.5


def test_the_status_bar_figure_is_kept_and_never_spoken(app):
    frame = ContextFrame()
    usage = Usage(frame)
    usage.refresh_context()
    frame.engine.answers[-1].set_result(42.5)
    app.ProcessPendingEvents()
    assert usage.context_percent == 42.5 and frame.refreshed == 1
    assert frame.transcript.said == []


def test_a_status_bar_request_that_fails_leaves_no_figure(app):
    frame = ContextFrame()
    usage = Usage(frame)
    usage.context_percent = 10
    usage.refresh_context()
    frame.engine.answers[-1].set_exception(
        engine.ControlRequestFailed(engine.STOPPED))
    app.ProcessPendingEvents()
    assert usage.context_percent is None and frame.transcript.said == []


def test_ctrl_u_speaks_the_figure_once_and_keeps_it(app):
    frame = ContextFrame()
    usage = Usage(frame)
    usage.speak()
    frame.engine.answers[-1].set_result(30)
    app.ProcessPendingEvents()
    assert usage.context_percent == 30
    assert frame.transcript.said == [
        "Context: 30 percent full. Plan usage arrives with Claude's first "
        "reply in this window. Usage details, under Account and usage in the "
        "Claude menu, has it now."]
    # The timeout finds the request answered and says nothing more.
    usage._speak(1, None)
    assert len(frame.transcript.said) == 1


def test_ctrl_u_speaks_without_the_figure_when_it_fails(app):
    frame = ContextFrame()
    usage = Usage(frame)
    usage.speak()
    frame.engine.answers[-1].set_exception(engine.ControlRequestFailed("no"))
    app.ProcessPendingEvents()
    assert len(frame.transcript.said) == 1
    assert not frame.transcript.said[0].startswith("Context")


def test_a_late_status_bar_answer_does_not_speak_for_ctrl_u(app):
    frame = ContextFrame()
    usage = Usage(frame)
    usage.refresh_context()
    usage.speak()
    status, spoken = frame.engine.answers
    status.set_result(20)
    app.ProcessPendingEvents()
    assert frame.transcript.said == []
    spoken.set_result(21)
    app.ProcessPendingEvents()
    assert frame.transcript.said[0].startswith("Context: 21 percent full.")
