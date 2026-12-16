"""Voice approvals without a microphone, voice or global keys: what is allowed
without asking, how a request is put into words, what a spoken answer means,
and the asking itself, one question at a time."""

import asyncio
import os
import threading
from types import SimpleNamespace

import pytest

from engine import ALLOW_FOR_CONVERSATION
from helpers import Clock
from voice import approvals as approvals_module
from voice import keys, policy
from voice.approvals import VoiceApprovals


# ---- allowed without asking ---------------------------------------------------

def test_reading_tools_are_allowed():
    for tool in ("Read", "Grep", "Glob", "WebSearch", "WebFetch"):
        assert policy.auto_allowed(tool, {}, [])


def test_commands_are_always_asked():
    assert policy.auto_allowed("Bash", {"command": "dir"}, []) is None


def test_edit_inside_the_folder_is_allowed(tmp_path):
    path = str(tmp_path / "notes.md")
    assert policy.auto_allowed("Write", {"file_path": path}, [str(tmp_path)])


def test_edit_outside_the_folder_is_asked(tmp_path):
    inside = tmp_path / "assistant"
    inside.mkdir()
    escape = os.path.join(str(inside), "..", "elsewhere.md")
    assert policy.auto_allowed("Edit", {"file_path": escape},
                               [str(inside)]) is None


def test_relative_edit_is_asked(tmp_path):
    assert policy.auto_allowed("Write", {"file_path": "notes.md"},
                               [str(tmp_path)]) is None


def test_connector_tools_by_verb():
    assert policy.auto_allowed("mcp__claude_ai_Gmail__search_threads", {}, [])
    assert policy.auto_allowed("mcp__calendar__listEvents", {}, [])
    assert policy.auto_allowed("mcp__claude_ai_Gmail__send_message", {},
                               []) is None
    # A read verb does not excuse a write verb beside it.
    assert policy.auto_allowed("mcp__drive__get_and_delete", {}, []) is None
    # Neither kind of verb: asked.
    assert policy.auto_allowed("mcp__thing__frobnicate", {}, []) is None


# ---- the question ---------------------------------------------------------------

def test_command_question_uses_its_description():
    asked = policy.question("Bash", {"command": "del *.bak",
                                     "description": "Delete the old copies"})
    assert asked == ("I'd like to run a command to delete the old copies. "
                     "Shall I go ahead?")


def test_file_question_names_only_the_file(tmp_path):
    asked = policy.question("Write", {"file_path": str(tmp_path / "a.txt")})
    assert asked == "I'd like to create the file a.txt. Shall I go ahead?"


def test_connector_question_reads_as_words():
    asked = policy.question("mcp__claude_ai_Gmail__send_message", {})
    assert asked == "I'd like to use gmail to send message. Shall I go ahead?"


# ---- spoken answers ---------------------------------------------------------------

@pytest.mark.parametrize("said, meaning", [
    ("Yes.", policy.YES),
    ("Go ahead.", policy.YES),
    ("Okay, do it.", policy.YES),
    ("One.", policy.YES),
    ("No.", policy.NO),
    ("Please don't.", policy.NO),
    ("Yes, but put it on the desktop.", policy.NO),
    ("Save it to my desktop instead.", policy.NO),
    ("Always.", policy.ALWAYS),
    ("Yes, always.", policy.ALWAYS),
    ("Yes, and don't ask again.", policy.ALWAYS),
    ("No, always ask me.", policy.NO),
    ("", policy.NO),
])
def test_spoken_answers(said, meaning):
    assert policy.parse_answer(said) == meaning


def test_a_spoken_no_reaches_claude_in_its_own_words():
    assert "put it on the desktop" in policy.denial("No, put it on the desktop")


# ---- asking --------------------------------------------------------------------

class FakeHotkeys:
    def __init__(self, on_press, **_kwargs):
        self.on_press = on_press
        self.stopped = False
        FakeHotkeys.last = self

    def start(self):
        pass

    def stop(self):
        self.stopped = True


@pytest.fixture
def build_approvals(monkeypatch):
    """`VoiceApprovals`, with its keys, cues and log replaced by fakes."""
    monkeypatch.setattr(approvals_module, "Hotkeys", FakeHotkeys)
    monkeypatch.setattr(approvals_module.sounds, "play_full", lambda _cue: 0.0)
    monkeypatch.setattr(approvals_module, "log", lambda *_a, **_k: None)
    return VoiceApprovals


@pytest.fixture
def voice(build_approvals):
    said = []
    approvals = build_approvals(said.append, lambda: None, lambda: False,
                                lambda: said.append("TRUSTED"))
    return approvals, said


async def _until(condition):
    for _ in range(200):
        if condition():
            return True
        await asyncio.sleep(0.01)
    return False


async def _until_asked(approvals):
    assert await _until(lambda: approvals.pending)


def _decided(approvals, tool="Bash", tool_input=None, heard=None, pressed=None,
             **options):
    """The decision on `tool`, answered once it is asked: `heard` as spoken
    words, or else `pressed` as a key's verdict."""
    async def run():
        task = asyncio.ensure_future(approvals.decide(
            tool, tool_input or {}, [], **options))
        await _until_asked(approvals)
        if heard is None:
            FakeHotkeys.last.on_press(pressed)
        else:
            assert approvals.answer_heard(heard)
        return await task

    return asyncio.run(run())


def test_spoken_yes_allows(voice):
    approvals, said = voice
    assert _decided(approvals, tool_input={"description": "List files"},
                    heard="Yes") is True
    assert said[0].startswith("I'd like to run a command to list files.")
    # The first question explains how to answer, with the voice key.
    press = keys.DEFAULT.press()
    assert press[0].upper() + press[1:] in said[0]
    assert FakeHotkeys.last.stopped


def test_asked_for_the_listen_lock_an_answer_is_simply_said(build_approvals):
    said = []
    approvals = build_approvals(said.append, lambda: None, lambda: False,
                                lambda: None, hands_free=True)
    assert _decided(approvals, tool_input={"description": "List files"},
                    heard="Yes") is True
    assert "Say yes, no, or always" in said[0]
    assert "Double tap Control" not in said[0]


def test_keys_still_registering_when_withdrawn_are_released(voice,
                                                            monkeypatch):
    registering, release = threading.Event(), threading.Event()

    class SlowHotkeys(FakeHotkeys):
        def start(self):
            registering.set()
            release.wait(2)

    monkeypatch.setattr(approvals_module, "Hotkeys", SlowHotkeys)
    approvals, _said = voice

    async def run():
        task = asyncio.ensure_future(approvals.decide("Bash", {}, []))
        assert await _until(registering.is_set)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert not SlowHotkeys.last.stopped
        release.set()
        for _ in range(200):
            if SlowHotkeys.last.stopped:
                break
            await asyncio.sleep(0.01)

    asyncio.run(run())
    assert SlowHotkeys.last.stopped


def test_spoken_no_refuses_with_the_words(voice):
    approvals, _said = voice
    assert "use the other folder" in _decided(
        approvals, heard="No, use the other folder")


def test_key_no_refuses_plainly(voice):
    approvals, _said = voice
    assert _decided(approvals, pressed=policy.NO) is False


def test_always_answers_allow_for_the_conversation(voice):
    # Remembering it is the engine's (test_engine_allow_always).
    approvals, said = voice
    assert _decided(approvals, "mcp__claude_ai_Gmail__send_message",
                    heard="Always") is ALLOW_FOR_CONVERSATION
    assert "I won't ask about that again in this conversation." in said


def test_always_to_a_command_moves_the_conversation_to_auto(voice):
    approvals, said = voice

    async def run():
        task = asyncio.ensure_future(approvals.decide("PowerShell", {}, []))
        await _until_asked(approvals)
        approvals.answer_heard("Always")
        assert await task is True
        # Not remembered per tool: Auto decides from here, and a command it
        # still passes back is asked about.
        task = asyncio.ensure_future(approvals.decide("PowerShell", {}, []))
        await _until_asked(approvals)
        approvals.answer_heard("Yes")
        return await task

    assert asyncio.run(run()) is True
    assert said.count("TRUSTED") == 1


def test_parallel_requests_are_asked_one_at_a_time(voice):
    approvals, said = voice

    async def run():
        first = asyncio.ensure_future(approvals.decide("Bash", {}, []))
        second = asyncio.ensure_future(approvals.decide(
            "mcp__mail__send", {}, []))
        await _until_asked(approvals)
        for _ in range(5):
            await asyncio.sleep(0)
        # Only the first has been asked.
        assert len([s for s in said if s.startswith("I'd like")]) == 1
        approvals.answer_heard("yes")
        assert await first is True
        await _until_asked(approvals)
        approvals.answer_heard("yes")
        return await second

    assert asyncio.run(run()) is True


def test_withdrawn_request_says_so(voice):
    approvals, said = voice

    async def run():
        task = asyncio.ensure_future(approvals.decide("Bash", {}, []))
        await _until_asked(approvals)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert not approvals.pending

    asyncio.run(run())
    assert said[-1] == "That request was withdrawn."


class ReadClock(Clock):
    """A Clock that counts its readings: the waiting loop reads it on every
    pass, so a new reading shows the loop has looked since the clock moved."""

    def __init__(self):
        super().__init__()
        self.reads = 0

    def __call__(self):
        self.reads += 1
        return super().__call__()


@pytest.fixture
def reminder_clock(monkeypatch):
    """The reminder timed by a ReadClock, which only the test moves. The loop
    still wakes on real time, every 0.01 s while busy and at most every 0.05 s
    while quiet, so the clock decides when a reminder is due, never the PC's
    load."""
    clock = ReadClock()
    monkeypatch.setattr(approvals_module, "time", SimpleNamespace(monotonic=clock))
    monkeypatch.setattr(approvals_module, "FIRST_REMINDER_S", 0.05)
    monkeypatch.setattr(approvals_module, "BUSY_POLL_S", 0.01)
    return clock


def _reminders(said):
    return [s for s in said if s.startswith("Still waiting")]


async def _moved_and_read(clock, seconds):
    """Move the clock on, and return once the waiting loop has read it."""
    clock.sleep(seconds)
    reads = clock.reads
    assert await _until(lambda: clock.reads > reads)


async def _reminded_when_due(clock, said):
    """No reminder while the clock stands still, then one once it reaches
    the time due."""
    await asyncio.sleep(0.1)
    assert not _reminders(said)
    clock.sleep(0.05)
    assert await _until(lambda: _reminders(said))


def test_no_reminder_while_the_microphone_is_open(voice, reminder_clock):
    approvals, said = voice

    async def run():
        task = asyncio.ensure_future(approvals.decide("Bash", {}, []))
        await _until_asked(approvals)
        approvals.mic_opened()
        await _moved_and_read(reminder_clock, 1)
        await asyncio.sleep(0.1)
        assert not _reminders(said)
        # Counted afresh from the microphone closing, not from the question.
        approvals.mic_closed()
        await _reminded_when_due(reminder_clock, said)
        approvals.answer_heard("yes")
        return await task

    assert asyncio.run(run()) is True
    assert len(_reminders(said)) == 1


def test_one_reminder_then_unanswered_is_a_no(voice, monkeypatch):
    approvals, said = voice
    monkeypatch.setattr(approvals_module, "FIRST_REMINDER_S", 0.05)
    monkeypatch.setattr(approvals_module, "GIVE_UP_S", 0.05)
    monkeypatch.setattr(approvals_module, "BUSY_POLL_S", 0.01)

    async def run():
        return await asyncio.wait_for(approvals.decide("Bash", {}, []), 2)

    assert asyncio.run(run()) == approvals_module.UNANSWERED_REASON
    assert len([s for s in said if s.startswith("Still waiting")]) == 1
    assert said[-1] == "No answer, so I've cancelled it."
    assert not approvals.pending


def test_reminder_counts_from_the_question_finishing(build_approvals,
                                                     reminder_clock):
    said = []
    speaking = [True]
    approvals = build_approvals(said.append, lambda: None,
                                lambda: speaking[0], lambda: None)

    async def run():
        task = asyncio.ensure_future(approvals.decide("Bash", {}, []))
        await _until_asked(approvals)
        # A reading while speaking restarts the count from the clock's new time.
        await _moved_and_read(reminder_clock, 1)
        assert not _reminders(said)
        speaking[0] = False
        await _reminded_when_due(reminder_clock, said)
        approvals.answer_heard("yes")
        return await task

    assert asyncio.run(run()) is True
    assert len(_reminders(said)) == 1


def test_speech_with_no_question_waiting_is_a_prompt(voice):
    approvals, _said = voice
    assert approvals.answer_heard("what time is it") is False


# ---- connector labels -----------------------------------------------------------

# The CLI's MCP status as it reports Hydra and a server that labels nothing.
STATUS = {"mcpServers": [
    {"name": "hydra", "status": "connected", "tools": [
        {"name": "read_message", "annotations": {"readOnly": True}},
        {"name": "send_message",
         "annotations": {"destructive": True, "openWorld": True}},
        {"name": "save_draft", "annotations": {}},
        {"name": "mark_read", "annotations": {}},
    ]},
    {"name": "claude.ai Calendar", "status": "connected", "tools": [
        {"name": "list_events"}, {"name": "delete_event"},
    ]},
    {"name": "claude.ai Gmail", "status": "needs-auth", "tools": []},
]}


def test_labels_are_read_from_the_status():
    labels = policy.tool_labels(STATUS)
    assert labels["mcp__hydra__read_message"] == policy.READS
    assert labels["mcp__hydra__send_message"] == policy.CHANGES
    # No label on a server that labels its other tools: it changes things.
    assert labels["mcp__hydra__save_draft"] == policy.CHANGES
    # A server that labels nothing is left to the name.
    assert "mcp__claude_ai_Calendar__list_events" not in labels


def test_a_label_beats_the_name():
    # "read" is a read verb, but the connector says it changes mail.
    assert policy.auto_allowed("mcp__hydra__mark_read", {}, [],
                               policy.CHANGES) is None
    assert policy.auto_allowed("mcp__x__frobnicate", {}, [], policy.READS)


def test_decide_uses_the_label_and_asks_the_cli_again_only_when_needed(voice):
    approvals, _said = voice
    asked = []

    async def status():
        asked.append(1)
        return STATUS

    async def run():
        assert await approvals.decide("mcp__hydra__read_message", {}, [],
                                      mcp_status=status) is True
        assert await approvals.decide("mcp__hydra__read_message", {}, [],
                                      mcp_status=status) is True
        # Unlabelled server: judged by the tool's name.
        assert await approvals.decide("mcp__claude_ai_Calendar__list_events",
                                      {}, [], mcp_status=status) is True

    asyncio.run(run())
    # Once for Hydra, once more for the tool it had no label for.
    assert len(asked) == 2


def test_decide_asks_about_a_tool_labelled_as_changing_things(voice):
    approvals, said = voice

    async def status():
        return STATUS

    assert _decided(approvals, "mcp__hydra__mark_read", pressed=policy.NO,
                    mcp_status=status) is False
    assert said
