"""One Claude giving way to another in a window: what the old one still
reports is not heard, its turn is ended for it, and a reply under way is not
stopped without asking. And what is said when Claude stops by itself."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest


wx = pytest.importorskip("wx")

import engine_events as ev  # noqa: E402
from ui import main_frame  # noqa: E402
from ui.main_frame import MainFrame  # noqa: E402


@pytest.fixture
def frame(monkeypatch):
    monkeypatch.setattr(main_frame.wx, "CallAfter",
                        lambda work, *args: work(*args))
    monkeypatch.setattr(main_frame.sounds, "play", lambda _name: None)
    made = MagicMock()
    made.voice = None
    made.updates.paused = False
    made.cwd = r"C:\Projects\Scratch"
    made._send_queue = []
    for name in ("_on_engine_event", "drop_engine", "_end_turn", "_may_resume",
                 "_announce_queued"):
        method = getattr(MainFrame, name)
        setattr(made, name,
                lambda *args, method=method: method(made, *args))
    return made


def test_a_replaced_engine_is_not_heard(frame):
    old, frame.engine = frame.engine, MagicMock()
    frame._on_engine_event(old, ev.AssistantText("late"))
    assert not frame.apply_event.called
    frame._on_engine_event(frame.engine, ev.AssistantText("now"))
    frame.apply_event.assert_called_once_with(ev.AssistantText("now"))


def test_dropping_an_engine_ends_its_turn(frame):
    engine, frame._turn_start = frame.engine, 100.0
    frame.drop_engine()
    assert engine.shutdown.called and frame.engine is None
    frame.transcript.set_busy.assert_called_once_with(False)
    # A Self Drive hands the machine back.
    assert frame._drive.notify_turn_ended.called
    assert frame.app_updates.ask_waiting.called


def test_dropping_an_idle_engine_hands_nothing_back(frame):
    frame._turn_start = None
    frame.drop_engine()
    assert not frame._drive.notify_turn_ended.called
    assert not frame.app_updates.ask_waiting.called


@pytest.mark.parametrize("resume", [None, "a-session"])
def test_a_welcome_held_for_the_old_engine_is_dropped(frame, resume):
    frame._welcome_msg = "Press Control Shift C to continue."
    frame._welcome_lead = "Updated."
    frame._mode_refused_at_start = "auto"
    MainFrame.restart_engine(frame, resume=resume)
    assert frame._welcome_msg is None and frame._welcome_lead == ""
    assert frame._mode_refused_at_start is None
    assert frame.show_welcome.called is (resume is None)


@pytest.mark.parametrize("busy, answer, resumes", [
    (False, None, True), (True, True, True), (True, False, False)])
def test_continuing_asks_before_it_stops_a_reply(frame, busy, answer, resumes):
    frame.engine.is_busy.return_value = busy
    frame._may_leave.return_value = answer
    frame._list_sessions.return_value = [SimpleNamespace(session_id="last")]
    MainFrame._on_continue_last(frame)
    assert frame._may_leave.called is busy
    assert frame.restart_engine.called is resumes


def test_claude_stopping_says_how_to_carry_on(frame):
    frame.history.defer.return_value = False
    MainFrame.apply_event(frame, ev.Stopped("exit code 1."))
    text, _title = frame.alert.call_args.args
    assert text == f"Claude has stopped: exit code 1. {main_frame.CARRY_ON}"


def test_a_message_typed_after_claude_stopped_says_so(frame):
    frame._send_queue = [("hello", "hello")]
    frame.engine.stopped = True
    frame._announce_queued()
    said = frame.transcript.announce_away.call_args.args[0]
    assert "Claude has stopped" in said and main_frame.CARRY_ON in said


@pytest.fixture
def failed(frame):
    """A window whose Claude did not start, with "later" typed since."""
    frame.history.defer.return_value = False
    frame.engine.send.return_value = False
    frame.engine.is_busy.return_value = False
    frame.transcript.draft.return_value = "later"
    frame._put_back = lambda *texts: MainFrame._put_back(frame, *texts)
    frame._really_send.return_value = False
    MainFrame.apply_event(frame, ev.StartFailed("no"))
    return frame


def test_a_message_sent_after_a_failed_start_goes_back_in_the_box(failed):
    MainFrame.send_message(failed, "hello")
    failed.transcript.set_draft.assert_called_once_with("hello\n\nlater")
    assert not failed.queue_send.called
    said = failed.transcript.announce_away.call_args.args[0]
    assert "that was not sent" in said and "N to try again" in said


@pytest.mark.parametrize("queued, said", [
    (["hello"], "that was not sent. Your message is back"),
    (["hello", "and this"], "2 messages were not sent. They are back")])
def test_a_message_waiting_for_a_start_that_fails_goes_back_in_the_box(
        failed, queued, said):
    # A new conversation, the way to try again, empties the queue.
    failed._send_queue = [(text, f"spoken: {text}") for text in queued]
    MainFrame.apply_event(failed, ev.StartFailed("no"))
    assert failed._send_queue == []
    failed.transcript.set_draft.assert_called_once_with(
        "\n\n".join([*queued, "later"]))
    assert said in failed.transcript.announce_away.call_args.args[0]


def test_with_no_engine_left_no_new_conversation_is_offered(failed):
    failed.engine = None
    MainFrame.send_message(failed, "hello")
    said = failed.transcript.announce_away.call_args.args[0]
    assert "that was not sent" in said and "try again" not in said


def test_words_spoken_after_a_failed_start_are_not_promised(failed):
    failed.voice = MagicMock()
    MainFrame.send_spoken(failed, "hello")
    assert failed._send_queue == []
    assert "was not sent" in failed.voice.say.call_args.args[0]


def test_a_new_engine_is_not_the_failed_one(failed, monkeypatch):
    monkeypatch.setattr(main_frame, "Engine", MagicMock())
    monkeypatch.setattr(main_frame.project_tools, "build_server", MagicMock())
    MainFrame.build_engine(failed)
    assert failed._start_failed is False
