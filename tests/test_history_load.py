"""What a resumed conversation says while it loads.

A LOAD CAN TAKE SIX SECONDS, and silence is the fault rather than the wait: a
load nobody acknowledges is indistinguishable from a window that has hung.
The line has to come late enough to survive the focus move that brought it
here, because a screen reader drops queued speech when focus changes, and not
at all if the load beats it.
"""

from types import SimpleNamespace

import pytest


wx = pytest.importorskip("wx")

from ui import history_load  # noqa: E402
from ui.history_load import HistoryLoad  # noqa: E402


class FakeTranscript:
    def __init__(self):
        self.said = []
        self.moves = []
        self.drawn = None

    def announce(self, text):
        self.said.append(text)

    def focus_input(self):
        self.moves.append("message box")

    def append_many(self, messages, done_text="", then=None):
        self.drawn = (list(messages), done_text, then)


class FakeCheckpoints:
    def __init__(self):
        self.points = []

    def add(self, uuid, text, commands):
        self.points.append(uuid)


class FakeFrame:
    """Only what HistoryLoad touches."""

    def __init__(self):
        self.transcript = FakeTranscript()
        self.status = []
        self.elapsed = []
        self.cwd = r"C:\projects\example"
        self.checkpoints = FakeCheckpoints()
        # The done callback of each load's disk read, oldest first.
        self.reads = []

    def Bind(self, *_args, **_kwargs):
        pass

    def set_status(self, text):
        self.status.append(text)

    def show_state(self):
        self.status.append("as the engine is")

    def show_elapsed(self, seconds):
        self.elapsed.append(seconds)

    def apply_event(self, event):
        pass

    def send_waiting(self):
        pass


class FakeTimer:
    def __init__(self, _owner):
        self.running = False

    def IsRunning(self):
        return self.running

    def Start(self, _ms):
        self.running = True

    def Stop(self):
        self.running = False


@pytest.fixture
def load(monkeypatch):
    monkeypatch.setattr(wx, "Timer", FakeTimer)
    monkeypatch.setattr(history_load.sounds, "play_heartbeat", lambda: None)
    frame = FakeFrame()
    monkeypatch.setattr(history_load, "run_off_ui",
                        lambda _work, done, *_args, **_kwargs: frame.reads.append(done))
    return HistoryLoad(frame), frame


def read(frame, lines, points=(), which=-1):
    """Answer a load's disk read, the latest by default."""
    frame.reads[which]((lines, list(points)))


def drawn_messages(frame):
    """What the transcript was last given to draw."""
    messages, _done_text, _then = frame.transcript.drawn
    return messages


def shown(frame):
    """The transcript has drawn what it was given."""
    _messages, _done_text, then = frame.transcript.drawn
    then()


def at(load, seconds, monkeypatch):
    """Fire the ticker as it would be fired `seconds` into the load."""
    monkeypatch.setattr(history_load, "time", SimpleNamespace(
        monotonic=lambda: load._started + seconds))
    load._on_tick(None)


def test_a_load_that_finishes_quickly_says_nothing_about_loading(load,
                                                                 monkeypatch):
    # No pause, no announcement needed.
    asked, frame = load
    asked.start("session-id")
    at(asked, history_load._SAY_AFTER - 0.1, monkeypatch)
    assert frame.transcript.said == []


def test_it_says_what_it_is_doing_once_the_focus_move_is_behind_it(
        load, monkeypatch):
    asked, frame = load
    asked.start("session-id")
    at(asked, history_load._SAY_AFTER, monkeypatch)
    assert frame.transcript.said == [history_load._LOADING]

    # And keeps saying so, in wording that does not read as a second load
    # starting.
    at(asked, history_load._SAY_AFTER + history_load._SAY_EVERY, monkeypatch)
    assert frame.transcript.said[-1] == history_load._STILL_LOADING


def test_a_lead_opens_the_loading_line_and_only_that_one(load, monkeypatch):
    """Spoken at once, the focus move after it would drop it."""
    asked, frame = load
    asked.start("session-id", preface="Remote Control is off.",
                lead="Claudio has updated.")
    assert frame.transcript.said == []
    at(asked, history_load._SAY_AFTER, monkeypatch)
    assert frame.transcript.said == [
        "Claudio has updated. Remote Control is off. " + history_load._LOADING]
    read(frame, [("You", "hello")])
    _messages, done_text, _then = frame.transcript.drawn
    assert done_text.startswith("Previous conversation loaded")


def test_a_lead_opens_the_loaded_line_when_the_load_beats_it(load):
    asked, frame = load
    asked.start("session-id", lead="Claudio has updated.")
    read(frame, [("You", "hello")])
    _messages, done_text, _then = frame.transcript.drawn
    assert done_text.startswith("Claudio has updated. Previous conversation")


def test_a_preface_with_no_lead_is_said_at_once(load):
    asked, frame = load
    asked.start("session-id", preface="Remote Control is off.")
    assert frame.transcript.said == ["Remote Control is off."]


def test_nothing_moves_focus_once_the_load_is_under_way(load):
    """A screen reader drops speech it has queued when focus moves, so a
    second move here swallows everything said about the load. The caller put
    focus in the message box on the way in."""
    asked, frame = load
    asked.start("session-id")
    read(frame, [("You", "hello"), ("Claude", "hello back")])

    assert frame.transcript.moves == []
    messages, done_text, _then = frame.transcript.drawn
    assert messages[-1][0] == "System" and "End of the previous" in messages[-1][1]
    assert "continue below" in done_text


def test_what_waits_for_the_load_runs_once_it_is_on_screen(load):
    asked, frame = load
    ran = []
    asked.when_loaded(lambda: ran.append("idle"))
    assert ran == ["idle"]

    asked.start("session-id")
    asked.when_loaded(lambda: ran.append("after"))
    read(frame, [("You", "hello")])
    assert ran == ["idle"]  # drawn is not on screen yet
    shown(frame)
    assert ran == ["idle", "after"]


def test_a_rewind_ends_the_history_with_its_own_line(load):
    asked, frame = load
    asked.start("session-id", ending="Rewound to before your message.")
    read(frame, [("You", "hello")])
    messages, done_text, _then = frame.transcript.drawn
    assert messages[-1] == ("System", "Rewound to before your message.")
    assert done_text == "Rewound to before your message."


def test_a_load_abandoned_by_a_restart_draws_nothing(load, monkeypatch):
    """Ctrl+N during a load: the old conversation must not be drawn into the
    new one, nor its rewind points kept, nor its "loaded" line said."""
    monkeypatch.setattr(wx, "CallAfter", lambda fn, *a: fn(*a))
    asked, frame = load
    ran = []
    asked.start("old-session")
    asked.when_loaded(lambda: ran.append("after"))
    asked.abandon()
    assert not asked.loading
    # Nothing loads next, so what waited runs once the restart has settled.
    assert ran == ["after"]

    read(frame, [("You", "old")], points=[("old-uuid", "old", False)])
    assert frame.transcript.drawn is None
    assert frame.checkpoints.points == []


def test_a_second_load_is_not_ended_by_the_first(load):
    """A resume during a resume: the first load's answer, arriving late, is
    neither drawn nor allowed to end the second load early."""
    asked, frame = load
    asked.start("first")
    asked.abandon()
    asked.start("second")
    read(frame, [("You", "first")], which=0)
    assert frame.transcript.drawn is None
    assert asked.loading

    read(frame, [("You", "second")], which=1)
    assert drawn_messages(frame)[0] == ("You", "second")
    assert asked.loading  # drawn is not on screen yet
    shown(frame)
    assert not asked.loading


def test_a_load_ends_with_the_status_the_engine_has(load):
    # A turn from the phone can begin during it.
    asked, frame = load
    asked.start("session-id")
    read(frame, [])
    shown(frame)
    assert frame.status[-1] == "as the engine is"
