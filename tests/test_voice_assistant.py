"""The voice assistant's logic without a window, microphone or voice: which
turns are spoken, how an interrupted turn hands over to a spoken prompt, the
style note on a spoken prompt, the engine's streamed text, and the background
process answering the peers pipe for both of its windows."""

import asyncio
from types import SimpleNamespace

import engine_events as ev
import peers
from engine import Engine
from history import format_session_messages
from ui.claude_updates import PAUSED_FOR_UPDATE
from ui.voice_turns import VoiceTurns
from voice import commands, prompt


# ---- the spoken-style note --------------------------------------------------

def test_spoken_prompt_round_trips():
    assert prompt.strip(prompt.wrap("what time is it")) == "what time is it"


def test_typed_prompt_is_left_alone():
    assert prompt.strip("what time is it") == "what time is it"


def test_resumed_history_shows_only_what_was_said():
    message = SimpleNamespace(message={"role": "user",
                                       "content": prompt.wrap("hello")})
    assert format_session_messages([message]) == [("You", "hello")]


# ---- spoken turns -------------------------------------------------------------

class FakeSpeaker:
    speaking = False
    cuts = 0

    def __init__(self):
        self.said = []

    def say(self, text):
        self.said.append(text)


class FakeEngine:
    def __init__(self, busy=False):
        self.busy = busy
        self.interrupted = False

    def is_busy(self):
        return self.busy

    def interrupt(self):
        self.interrupted = True


class FakeFrame:
    def __init__(self, busy=False):
        self.engine = FakeEngine(busy)
        self.sent = []
        self.queue_discarded = False

    def send_spoken(self, text, after_turn=False):
        self.sent.append((text, after_turn))

    def discard_queued(self):
        self.queue_discarded = True

    def stop_by_voice(self):
        if not self.engine.busy:
            return False
        self.engine.interrupt()
        return True


def assistant(busy=False):
    speaker = FakeSpeaker()
    frame = FakeFrame(busy)
    turns = VoiceTurns(frame, speaker)
    return turns, frame, speaker


def test_spoken_reply_is_said_sentence_by_sentence():
    turns, _frame, speaker = assistant()
    turns.heard("hello")
    turns.on_delta("Hi there. How can", idle=False)
    assert speaker.said == ["Hi there."]
    turns.on_delta(" I help?", idle=False)
    turns.on_block_end(idle=False)
    assert speaker.said == ["Hi there.", "How can I help?"]


def test_a_line_the_screen_reader_cuts_off_ends_the_answer():
    """Sentences still being written are not read past the gap, the turn
    ends without Done, and the next spoken turn is spoken again."""
    turns, _frame, speaker = assistant()
    turns.heard("hello")
    turns.on_delta("Hi there. ", idle=False)
    speaker.cuts += 1
    turns.on_delta("More to come. ", idle=False)
    turns.on_block_end(idle=False)
    assert speaker.said == ["Hi there."]
    assert turns.on_turn_complete(ev.TurnResult(reason="completed"),
                                  False) is True
    assert speaker.said == ["Hi there."]
    turns.on_busy(False)
    turns.heard("and now")
    turns.on_delta("Heard again. ", idle=False)
    assert speaker.said == ["Hi there.", "Heard again."]


def test_typed_turn_is_not_spoken():
    turns, _frame, speaker = assistant()
    turns.on_delta("Hi there. ", idle=False)
    turns.on_block_end(idle=False)
    assert speaker.said == []
    assert turns.on_turn_complete(ev.TurnResult(reason="completed"), True) is False


def test_background_output_is_not_spoken():
    turns, _frame, speaker = assistant()
    turns.heard("hello")
    turns.on_delta("A task finished. ", idle=True)
    assert speaker.said == []


def test_text_written_while_listening_is_dropped():
    turns, _frame, speaker = assistant()
    turns.heard("first")
    turns.listening()
    turns.on_delta("Said over the microphone. ", idle=False)
    assert speaker.said == []


def test_speaking_over_a_turn_interrupts_and_waits_for_it():
    turns, frame, speaker = assistant(busy=True)
    turns.heard("never mind, do this")
    assert frame.engine.interrupted
    assert frame.sent == [("never mind, do this", True)]
    # The interrupted turn's last words and its ending are not spoken.
    turns.on_delta("Still going. ", idle=False)
    assert turns.on_turn_complete(ev.TurnResult(reason="aborted_streaming"), True)
    assert speaker.said == []
    # It ends; the spoken prompt's own turn is spoken.
    turns.on_busy(False)
    assert turns.active and not turns.replacing
    turns.on_delta("Done that. ", idle=False)
    assert speaker.said == ["Done that."]


def test_saying_stop_ends_the_turn_without_a_word():
    turns, frame, speaker = assistant()
    turns.heard("what's the weather")
    frame.engine.busy = True
    turns.heard("Stop.")
    assert frame.engine.interrupted
    assert frame.queue_discarded
    assert frame.sent == [("what's the weather", False)]
    # What the stopped turn still writes, and how it ended, are not said.
    turns.on_delta("It is sunny. ", idle=False)
    turns.on_block_end(idle=False)
    assert turns.on_turn_complete(ev.TurnResult(reason="aborted_streaming"), False)
    turns.on_busy(False)
    assert speaker.said == []
    assert not turns.active and not turns.stopping


def test_saying_stop_drops_a_spoken_prompt_waiting_behind_the_turn():
    turns, frame, _speaker = assistant(busy=True)
    turns.heard("do this instead")
    assert turns.replacing
    turns.heard("never mind")
    assert frame.queue_discarded and not turns.replacing


def test_saying_stop_with_nothing_running_is_harmless():
    turns, frame, speaker = assistant()
    turns.heard("cancel")
    assert frame.sent == [] and not frame.engine.interrupted
    assert not turns.active and speaker.said == []


def test_saying_stop_answers_a_waiting_question_quietly():
    turns, _frame, _speaker = assistant()
    loop = asyncio.new_event_loop()
    try:
        future = loop.create_future()
        from voice.approvals import _Question
        question = _Question("Bash", loop, future)
        turns.approvals._pending = question
        turns.heard("stop")
        loop.run_until_complete(asyncio.sleep(0))
        assert question.stood_down
        assert future.result() == ("no", None)
    finally:
        loop.close()


def test_only_the_whole_utterance_is_a_stop():
    assert commands.wants_stop("Stop.")
    assert commands.wants_stop("Never mind!")
    assert commands.wants_stop("That's enough")
    assert not commands.wants_stop("Stop the timer.")
    assert not commands.wants_stop("Cancel my three o'clock.")
    assert not commands.wants_stop("")


def test_spoken_turn_with_nothing_to_say_says_so():
    turns, _frame, speaker = assistant()
    turns.heard("clear that")
    assert turns.on_turn_complete(ev.TurnResult(reason="completed"), False)
    assert speaker.said == ["Done."]
    turns.on_busy(False)
    assert not turns.active


def test_spoken_turn_that_fails_says_why():
    turns, _frame, speaker = assistant()
    turns.heard("hello")
    assert turns.on_turn_complete(ev.TurnResult(reason="prompt_too_long"), False)
    assert len(speaker.said) == 1 and speaker.said[0] != "Done."


# ---- the engine's streamed text ---------------------------------------------

def stream(event, parent=None):
    return {"type": "stream_event", "uuid": "u", "session_id": "s",
            "event": event, "parent_tool_use_id": parent}


def delta(text, parent=None):
    return stream({"type": "content_block_delta", "index": 0,
                   "delta": {"type": "text_delta", "text": text}}, parent)


def test_engine_reports_reply_text_as_it_is_written():
    seen = []
    eng = Engine(seen.append, permission_handler=None, stream_text=True)

    async def raw():
        for message in (
            delta("Hel"),
            delta("lo."),
            stream({"type": "content_block_delta", "index": 0,
                    "delta": {"type": "thinking_delta", "thinking": "hmm"}}),
            delta("from a subagent", parent="tool-1"),
            stream({"type": "content_block_stop", "index": 0}),
        ):
            yield message

    eng.client = SimpleNamespace(_query=SimpleNamespace(receive_messages=raw))
    asyncio.run(eng._reader())
    written = [e for e in seen if isinstance(e, (ev.TextDelta, ev.TextBlockEnd))]
    assert written == [
        ev.TextDelta("Hel", idle=True),
        ev.TextDelta("lo.", idle=True),
        ev.TextBlockEnd(idle=True),
    ]


# ---- one process, two windows, one pipe -------------------------------------

class Window:
    def __init__(self, title, pids, refuses=False):
        self.title, self.pids, self.refuses = title, pids, refuses
        self.events = []

    def peer_status(self):
        return {"pid": 1, "title": self.title, "busy": self.title == "busy",
                "updating": False}

    def peer_pause(self):
        if self.refuses:
            return {"paused": False}
        self.events.append("paused")
        return {"paused": True, "pids": self.pids}

    def peer_resume(self):
        self.events.append("resumed")


def process(*windows):
    answer = peers._Process()
    answer.handlers = list(windows)
    return answer


def test_process_answers_for_every_window():
    status = process(Window("launcher", []), Window("busy", [])).peer_status()
    assert status["busy"] and "launcher" in status["title"]


def test_process_pauses_every_window_and_merges_their_claudes():
    reply = process(Window("a", [1, 2]), Window("b", [2, 3])).peer_pause()
    assert reply == {"paused": True, "pids": [1, 2, 3]}


def test_one_window_refusing_resumes_the_others():
    first = Window("a", [1])
    reply = process(first, Window("b", [2], refuses=True)).peer_pause()
    assert reply == {"paused": False}
    assert first.events == ["paused", "resumed"]


def test_a_closed_window_is_no_longer_answered_for(monkeypatch):
    # The registry alone: a real listener would make this process a Claudio
    # window to every Claudio on the machine for the rest of the run.
    monkeypatch.setattr(peers, "_start_listening", lambda: None)
    window = Window("a", [])
    peers.serve(window)
    assert window in peers.local_handlers()
    peers.withdraw(window)
    assert window not in peers.local_handlers()


# ---- starting afresh ------------------------------------------------------------

def test_only_the_whole_utterance_asks_for_a_new_conversation():
    assert commands.wants_new_conversation("Clear.")
    assert commands.wants_new_conversation("New conversation!")
    assert commands.wants_new_conversation("start a new conversation")
    assert not commands.wants_new_conversation("Clear my flagged emails.")
    assert not commands.wants_new_conversation("")


class FreshFrame(FakeFrame):
    def __init__(self, busy=False):
        super().__init__(busy)
        self.fresh = 0
        self.updates = SimpleNamespace(paused=False)

    def new_conversation(self):
        self.fresh += 1


def fresh_assistant(minutes=30, busy=False):
    import settings
    settings.ASSISTANT_FRESH_AFTER.save(minutes)
    speaker = FakeSpeaker()
    frame = FreshFrame(busy)
    return VoiceTurns(frame, speaker), frame, speaker


def test_saying_new_conversation_starts_one_and_sends_nothing():
    turns, frame, speaker = fresh_assistant()
    turns.heard("New conversation.")
    assert frame.fresh == 1
    assert frame.sent == []
    assert speaker.said == ["New conversation."]


def test_no_new_conversation_is_claimed_while_paused_for_an_update():
    turns, frame, speaker = fresh_assistant()
    frame.updates.paused = True
    turns.heard("New conversation.")
    assert frame.fresh == 0
    assert speaker.said == [PAUSED_FOR_UPDATE]


def test_a_request_after_a_quiet_spell_starts_afresh():
    turns, frame, _speaker = fresh_assistant(minutes=30)
    turns.on_turn_complete(ev.TurnResult(reason="completed"), True)
    turns._last_turn_at -= 31 * 60
    turns.heard("what's on my calendar")
    assert frame.fresh == 1
    # Held for the new session rather than sent into the old one.
    assert frame.sent == [("what's on my calendar", True)]


def test_a_request_soon_after_carries_on():
    turns, frame, _speaker = fresh_assistant(minutes=30)
    turns.on_turn_complete(ev.TurnResult(reason="completed"), True)
    turns.heard("and the next one")
    assert frame.fresh == 0
    assert frame.sent == [("and the next one", False)]


def test_never_keeps_the_conversation():
    turns, frame, _speaker = fresh_assistant(minutes=0)
    turns.on_turn_complete(ev.TurnResult(reason="completed"), True)
    turns._last_turn_at -= 10 * 3600
    turns.heard("and the next one")
    assert frame.fresh == 0
