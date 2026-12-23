"""The listen lock without a microphone, a model or a screen reader: the
lock's own words, the lock turning on and off, and where what it
hears goes."""

import os
import sys
import threading
import time
from types import SimpleNamespace

import numpy as np
import pytest
import wx

import peers
import settings
from helpers import Clock, settle, windows_only
from ui import voice_listener
from ui.voice_listener import ASSISTANT, VoiceListener, Window
from ui.voice_turns import VoiceTurns
from voice import commands
from voice import lock as listen_lock


# ---- the lock's own words ---------------------------------------------------

@pytest.mark.parametrize("said", ["Stop.", "cancel", "Stop it!", "Cancel that."])
def test_the_lock_stops_on_stop_and_cancel(said):
    assert commands.wants_lock_stop(said)


@pytest.mark.parametrize("said", ["enough", "never mind", "be quiet",
                                  "stop the timer"])
def test_the_lock_does_not_stop_on_what_is_said_to_the_room(said):
    assert not commands.wants_lock_stop(said)


def test_the_voice_key_keeps_its_longer_list():
    assert commands.wants_stop("never mind")


def test_stop_listening_is_its_own_command():
    assert commands.wants_stop_listening("Stop listening.")
    assert not commands.wants_lock_stop("stop listening")
    assert not commands.wants_stop_listening("stop listening to the radio")


def test_mute_and_unmute_are_whole_commands():
    assert commands.wants_mute("Mute.")
    assert commands.wants_mute("Okay, mute the microphone.")
    assert commands.wants_unmute("Un-mute.")
    assert commands.wants_unmute("Unmute please.")
    assert not commands.wants_mute("mute the television in the kitchen")
    assert not commands.wants_unmute("mute")


def test_unmute_is_heard_however_it_is_put():
    # Each as recognition wrote down what was said to a muted lock.
    for said in ("Unmute Claudio", "Turn off mute.", "Mute off",
                 "Okay, here we go. Unmute."):
        assert commands.wants_unmute(said), said
    assert not commands.wants_unmute("Okay, here we go. Mute.")
    assert not commands.wants_unmute("Unmute the television in the kitchen")


def test_mute_does_not_take_the_end_of_a_request():
    assert commands.wants_mute("Mute Claudio")
    assert not commands.wants_mute("Read me the error. Mute.")


# ---- the lock ---------------------------------------------------------------

class FakeMic:
    fail = None
    # Called inside `start`, as an end arriving while a real microphone opens.
    during_start = None

    def __init__(self, _utterances, on_started, on_heard, on_lost,
                 on_moved=None, on_ended=None):
        self.on_ended = on_ended
        self.on_started, self.on_heard, self.on_lost = (on_started, on_heard,
                                                        on_lost)
        self.on_moved = on_moved
        self.stopped = False
        self.opened = threading.Event()

    def start(self):
        if FakeMic.fail:
            from voice.recorder import RecorderError
            raise RecorderError(FakeMic.fail)
        if FakeMic.during_start:
            FakeMic.during_start()
        self.opened.set()

    def stop(self):
        self.stopped = True
        return True


class Handler:
    muted = False

    def lock_muted(self):
        return self.muted

    def __init__(self):
        self.events = []
        self.ended = threading.Event()
        self.ready = threading.Event()
        self.ready.set()
        self.start = True
        self.quiet = 0
        self.listening = threading.Event()

    def lock_ready(self):
        self.ready.wait(2)
        return self.start

    def lock_hotwords(self):
        return "Hydra"

    def lock_listening(self):
        self.listening.set()

    def lock_speech(self):
        self.events.append(("speech",))
        return "the window"

    def lock_quiet(self):
        self.quiet += 1

    def lock_heard(self, text, going_to):
        self.events.append(("heard", text))
        self.going_to = going_to

    def lock_nothing(self, reason):
        self.events.append(("nothing", reason))

    def lock_moved(self, name):
        self.events.append(("moved", name))

    def lock_ended(self, reason, message):
        self.events.append(("ended", reason, message))
        self.ended.set()


@pytest.fixture
def quiet_lock(monkeypatch):
    monkeypatch.setattr(FakeMic, "fail", None)
    monkeypatch.setattr(FakeMic, "during_start", None)
    monkeypatch.setattr(listen_lock, "OpenMic", FakeMic)
    monkeypatch.setattr(listen_lock.vad, "speech_s", lambda _audio: 0)
    cues = []
    monkeypatch.setattr(listen_lock.sounds, "play_full", cues.append)

    def build(transcribe=None, idle_s=0, ready=True, start=True):
        handler = Handler()
        handler.cues = cues
        handler.start = start
        if not ready:
            handler.ready.clear()

        def text_of(samples, hotwords):
            assert hotwords == "Hydra"
            return SimpleNamespace(text=f"said {len(samples)}", rejected=None)

        lock = listen_lock.ListenLock(transcribe or text_of, handler, 5,
                                      idle_s, "voice_lock_on")
        lock.start()
        return lock, handler
    return build


def test_utterances_are_sent_in_the_order_they_were_said(quiet_lock):
    lock, handler = quiet_lock()
    lock._mic.on_started()
    for size in (1, 2, 3):
        lock._mic.on_heard(np.zeros(size))
    assert settle(lambda: len(handler.events) == 4)
    assert handler.events == [("speech",), ("heard", "said 1"),
                              ("heard", "said 2"), ("heard", "said 3")]
    assert handler.quiet == 3
    # Where the words go travels with them, as `lock_speech` said.
    assert handler.going_to == "the window"
    lock.end(listen_lock.KEY)


def test_an_utterance_with_no_words_is_reported_as_nothing(quiet_lock):
    lock, handler = quiet_lock(
        transcribe=lambda _s, _h: SimpleNamespace(text="", rejected="silence"))
    lock._mic.on_heard(np.zeros(4))
    assert settle(lambda: handler.events)
    assert handler.events == [("nothing", "silence")]
    lock.end(listen_lock.KEY)


def test_speech_that_leaves_nothing_ends_without_a_sound(quiet_lock):
    lock, handler = quiet_lock()
    assert settle(lambda: "voice_lock_on" in handler.cues)
    lock._mic.on_started()
    lock._mic.on_ended()
    assert handler.quiet == 1
    assert handler.events == [("speech",)]
    assert handler.cues == ["voice_lock_on"]
    lock.end(listen_lock.KEY)


def test_the_microphone_waits_until_the_handler_is_ready(quiet_lock):
    lock, handler = quiet_lock(ready=False)
    assert not lock._mic.opened.wait(0.2)
    assert "voice_lock_on" not in handler.cues
    handler.ready.set()
    assert lock._mic.opened.wait(2)
    # The on tone means listening: it plays once the microphone is open.
    assert settle(lambda: "voice_lock_on" in handler.cues)
    # The handler hears it is listening only after the microphone and the cue.
    assert handler.listening.wait(2)
    lock.end(listen_lock.KEY)


def test_cancel_before_the_microphone_opens_calls_the_lock_off(quiet_lock):
    lock, handler = quiet_lock(start=False)
    assert handler.ended.wait(2)
    assert handler.events == [("ended", listen_lock.CANCELLED, None)]
    assert not lock._mic.opened.is_set()
    assert "voice_lock_on" not in handler.cues
    assert not handler.listening.is_set()


def test_a_microphone_that_will_not_open_ends_it_as_lost(quiet_lock):
    FakeMic.fail = "Could not open the microphone: no device."
    _lock, handler = quiet_lock()
    assert handler.ended.wait(2)
    assert handler.events == [("ended", listen_lock.LOST,
                               "Could not open the microphone: no device.")]


def test_an_end_while_the_microphone_opens_is_the_last_word(quiet_lock,
                                                          monkeypatch):
    lock, handler = quiet_lock(ready=False)
    monkeypatch.setattr(FakeMic, "during_start",
                        lambda: lock.end(listen_lock.KEY))
    handler.ready.set()
    assert handler.ended.wait(2)
    # A negative check: nothing follows the end, in this time.
    assert not handler.listening.wait(0.3)
    assert "voice_lock_on" not in handler.cues
    assert handler.events == [("ended", listen_lock.KEY, None)]


def test_ending_twice_at_once_says_so_once(quiet_lock):
    lock, handler = quiet_lock()
    lock.end(listen_lock.KEY)
    lock.end(listen_lock.SPOKEN)
    assert handler.events == [("ended", listen_lock.KEY, None)]
    assert lock._mic.stopped and not lock.on


def speaking_lock(quiet_lock, **kwargs):
    """A lock hearing an utterance of 7 samples that has not yet ended."""
    lock, handler = quiet_lock(**kwargs)
    assert settle(lock._working.is_set)
    lock._cut = SimpleNamespace(speaking=True, flush=lambda: np.zeros(7),
                                recent=lambda: "levels")
    lock._mic.on_started()
    return lock, handler


def test_the_key_sends_the_utterance_being_heard_before_the_lock_ends(
        quiet_lock):
    lock, handler = speaking_lock(quiet_lock)
    lock.end(listen_lock.KEY)
    assert handler.ended.wait(2)
    assert handler.events == [("speech",), ("heard", "said 7"),
                              ("ended", listen_lock.KEY, None)]


def test_the_key_waits_for_an_utterance_being_recognised(quiet_lock):
    started, release = threading.Event(), threading.Event()

    def slow(samples, _hotwords):
        started.set()
        release.wait(5)
        return SimpleNamespace(text=f"said {len(samples)}", rejected=None)

    lock, handler = quiet_lock(transcribe=slow)
    assert settle(lock._working.is_set)
    lock._mic.on_heard(np.zeros(3))
    assert started.wait(2)
    lock.end(listen_lock.KEY)
    # Still on, so the key cannot start another lock meanwhile.
    assert lock.on and not handler.ended.is_set()
    release.set()
    assert handler.ended.wait(2)
    assert handler.events == [("heard", "said 3"),
                              ("ended", listen_lock.KEY, None)]


@pytest.mark.parametrize("reason", [listen_lock.SPOKEN, listen_lock.IDLE,
                                    listen_lock.STOPPED])
def test_any_other_end_drops_what_was_being_heard(quiet_lock, reason):
    lock, handler = speaking_lock(quiet_lock)
    lock.end(reason)
    assert handler.events == [("speech",), ("ended", reason, None)]
    assert not lock.on


def test_a_microphone_lost_ends_it_with_the_reason(quiet_lock):
    lock, handler = quiet_lock()
    lock._mic.on_lost("The microphone stopped sending sound.")
    assert handler.events == [("ended", listen_lock.LOST,
                               "The microphone stopped sending sound.")]


def test_a_new_microphone_is_named_only_while_the_lock_is_on(quiet_lock):
    lock, handler = quiet_lock()
    lock._mic.on_moved("AirPods")
    assert handler.events == [("moved", "AirPods")]
    lock.end(listen_lock.KEY)
    lock._mic.on_moved("Desk mic")
    assert ("moved", "Desk mic") not in handler.events


def test_nothing_said_for_the_idle_time_ends_it(quiet_lock):
    _lock, handler = quiet_lock(idle_s=0.1)
    assert handler.ended.wait(2)
    assert handler.events == [("ended", listen_lock.IDLE, None)]


def test_speech_puts_off_the_idle_ending(quiet_lock, monkeypatch):
    # The watcher checks every idle_s of real time against a clock only the
    # test moves, so its verdict cannot depend on how busy the PC is.
    clock = Clock()
    monkeypatch.setattr(listen_lock, "time", SimpleNamespace(monotonic=clock))
    lock, handler = quiet_lock(idle_s=0.05)
    for _ in range(4):
        clock.sleep(0.04)
        lock._mic.on_started()
        threading.Event().wait(0.1)
    assert lock.on
    clock.sleep(0.05)
    assert handler.ended.wait(2)
    assert handler.events[-1] == ("ended", listen_lock.IDLE, None)


# ---- the keys ---------------------------------------------------------------

class FakeLock:
    def __init__(self, *args):
        self.cue = args[-1]
        self.on = False
        self.ended = []

    def start(self):
        self.on = True

    def end(self, reason, message=None):
        self.ended.append(reason)
        self.on = False


@pytest.fixture
def service(monkeypatch):
    from voice import service as service_module

    monkeypatch.setattr(service_module.listen_lock, "ListenLock", FakeLock)
    cues = []
    monkeypatch.setattr(service_module.sounds, "play_full", cues.append)
    handler = SimpleNamespace(lock_starting=lambda: "voice_lock_on")
    built = service_module.VoiceService(
        "base.en", on_listening=lambda: "voice_start", on_heard=print,
        on_nothing=print, on_error=print, lock_key=None, lock_handler=handler)
    built.cues = cues
    built.handler = handler
    return built


def test_the_lock_key_turns_it_on_and_off(service):
    service._on_lock_key()
    # The tone is the lock's to play, once its microphone is open.
    assert service.locked and service._listen_lock.cue == "voice_lock_on"
    service._on_lock_key()
    assert not service.locked
    assert service._listen_lock.ended == [listen_lock.KEY]


def test_the_voice_key_ends_the_lock_instead_of_recording(service):
    service._on_lock_key()
    service._on_trigger()
    assert not service.locked
    assert not service._recorder.recording


def test_nowhere_to_send_keeps_the_lock_off(service):
    service.handler.lock_starting = lambda: None
    service._on_lock_key()
    assert not service.locked


def test_stopping_voice_ends_the_lock(service):
    service._on_lock_key()
    service.stop()
    assert service._listen_lock.ended == [listen_lock.STOPPED]


# ---- the Assistant ----------------------------------------------------------

class Speaker:
    speaking = False
    cuts = 0

    def __init__(self):
        self.said = []

    def say(self, text):
        self.said.append(text)


class Engine:
    def __init__(self, busy):
        self.busy = busy
        self.interrupted = False

    def is_busy(self):
        return self.busy

    def interrupt(self):
        self.interrupted = True


class Frame:
    def __init__(self, busy=False):
        self.engine = Engine(busy)
        self.sent = []
        self.stopped = False

    def send_spoken(self, text, after_turn=False):
        self.sent.append((text, after_turn))

    def discard_queued(self):
        pass

    def stop_by_voice(self):
        self.stopped = True
        return True


def test_the_assistant_waits_for_a_running_turn_rather_than_interrupting():
    frame = Frame(busy=True)
    turns = VoiceTurns(frame, Speaker())
    turns.heard("and the hallway one too", locked=True)
    assert not frame.engine.interrupted
    assert frame.sent == [("and the hallway one too", True)]
    assert turns.replacing


def test_the_assistant_in_the_lock_sends_never_mind_rather_than_stopping():
    frame = Frame(busy=True)
    turns = VoiceTurns(frame, Speaker())
    turns.heard("never mind", locked=True)
    assert not frame.stopped and frame.sent
    turns.heard("stop", locked=True)
    assert frame.stopped


# ---- a project window ---------------------------------------------------------

def window(busy=False):
    from ui.listen_lock import ListenLock

    calls = []
    frame = SimpleNamespace(
        voice=None,
        transcript=SimpleNamespace(read_away=lambda speak: setattr(
            frame, "reading_away", speak)),
        engine=Engine(busy),
        send_message=lambda text: calls.append(("sent", text)),
        discard_queued=lambda: calls.append("discarded"),
        stop_by_voice=lambda: calls.append("stopped"),
        takes_spoken_for=lambda hwnd: hwnd == 7,
        live_drive=lambda: None,
        withdraw_notice=lambda: calls.append("notice withdrawn"),
    )
    frame.calls = calls
    lock = ListenLock(frame, 7)
    return frame, lock


def test_a_window_joins_a_running_turn(app):
    # Held until the turn ends, "stop that, do this instead" would arrive
    # after the work it was meant to stop.
    frame, lock = window(busy=True)
    lock.take("check the garage too")
    assert frame.calls == [("sent", "check the garage too")]


def test_a_window_with_nothing_running_sends_at_once(app):
    frame, lock = window()
    lock.take("check the garage")
    assert frame.calls == [("sent", "check the garage")]


def test_a_window_reads_its_replies_to_the_lock_when_not_in_front(app):
    frame, lock = window()
    lock.take("check the garage")
    assert frame.reading_away == lock.speak_off_screen


def test_talked_to_from_another_app_a_window_reads_its_reply_there(app):
    frame, lock = window(busy=True)
    lock.take_away("check the garage")
    assert frame.reading_away == lock.speak_off_screen
    # Not the lock: a request joins a running turn, as typed would.
    assert frame.calls == [("sent", "check the garage")]


def test_from_another_app_a_spoken_answer_goes_to_the_question(app):
    frame, lock = window()
    lock.approvals = LockApprovals()
    lock.take_away("yes")
    assert frame.calls == []


def test_the_voice_key_moving_on_ends_reading_from_away(app):
    frame, lock = window()
    changes = []
    frame.transcript.end_away = lambda: changes.append("end away")
    assert lock.state(7, "moved")
    wx.Yield()
    assert changes == ["end away"]
    assert not lock.on


def test_a_window_stops_on_stop_and_drops_what_was_waiting(app):
    frame, lock = window(busy=True)
    lock.take("Stop.")
    assert frame.calls == ["discarded", "stopped"]


class LockApprovals:
    pending = True

    def __init__(self):
        self.answers = []
        self.stood_down = False

    def answer_heard(self, text):
        self.answers.append(text)
        return True

    def stand_down(self):
        self.stood_down = True


def test_a_window_takes_a_spoken_answer_to_its_question(app):
    frame, lock = window(busy=True)
    lock.approvals = LockApprovals()
    lock.take("yes")
    assert lock.approvals.answers == ["yes"]
    assert frame.calls == []


def test_stop_answers_a_windows_question_no(app):
    frame, lock = window(busy=True)
    lock.approvals = LockApprovals()
    lock.take("Stop.")
    assert lock.approvals.stood_down
    assert frame.calls == ["discarded", "stopped"]


def test_a_window_silences_its_own_voice_as_the_user_speaks(app):
    class WindowSpeaker:
        def __init__(self):
            self.events = []

        def silence(self):
            self.events.append("silence")

        def hold(self):
            self.events.append("hold")

        def release(self):
            self.events.append("release")

    mic = []
    frame, lock = window()
    changes = []
    frame.transcript.hush = lambda: changes.append("hush")
    frame.transcript.read_away = lambda speak: changes.append("read away")
    frame.transcript.go_quiet = lambda: changes.append("quiet")
    frame.transcript.end_quiet = lambda: changes.append("speak")
    speaker = WindowSpeaker()
    lock._speaker = speaker
    lock.approvals = SimpleNamespace(
        mic_opened=lambda: mic.append("open"),
        mic_closed=lambda: mic.append("closed"))
    assert lock.state(7, "on") and lock.on
    lock.state(7, "hearing")
    lock.state(7, "quiet")
    assert speaker.events == ["silence", "hold", "release"]
    assert mic == ["open", "closed"]
    lock.state(7, "away")
    assert not lock.on
    lock.state(7, "off")
    assert not lock.state(8, "on")
    wx.Yield()
    # The lock reads replies away from the window; barge-in drops the rest of
    # the reply; talking to something else quietens the window, and the lock
    # ending lets it speak again.
    assert changes == ["read away", "hush", "quiet", "speak"]


def test_take_spoken_takes_a_locked_prompt_whatever_is_in_front(app,
                                                               monkeypatch):
    from ui import main_frame
    from ui.main_frame import MainFrame

    later = []
    monkeypatch.setattr(main_frame.wx, "CallAfter",
                        lambda f, *a: later.append((f, a)))
    frame = SimpleNamespace(_hwnd=7, offer_stop_reader="offer",
                            listen_lock=SimpleNamespace(take="take locked",
                                                        take_away="take away"),
                            takes_spoken_for=lambda hwnd: hwnd == 7,
                            _drive_active=lambda: False)
    assert MainFrame.take_spoken(frame, 7, "hello", peers.SPOKEN_LOCK)
    # The one-time offer to let Claudio stop the screen reader comes first.
    assert later == [("offer", ()), ("take locked", ("hello",))]
    assert not MainFrame.take_spoken(frame, 8, "hello", peers.SPOKEN_LOCK)
    later.clear()
    # From another app, a reply read away comes first even for "repeat".
    assert MainFrame.take_spoken(frame, 7, "repeat", peers.SPOKEN_AWAY)
    assert later == [("offer", ()), ("take away", ("repeat",))]


def test_during_a_drive_spoken_words_are_the_drives(app, monkeypatch):
    # Said with the voice key while the drive's dialog (9) is in front, they
    # are taken for the project's window, which the listener goes on talking
    # to once the dialog has closed.
    from ui import main_frame
    from ui.main_frame import MainFrame

    later = []
    monkeypatch.setattr(main_frame.wx, "CallAfter",
                        lambda f, *a: later.append((f, a)))
    frame = SimpleNamespace(_hwnd=7, offer_stop_reader="offer",
                            listen_lock=SimpleNamespace(to_drive="to drive"),
                            takes_spoken_for=lambda hwnd: hwnd in (7, 9),
                            _drive_active=lambda: True)
    assert MainFrame.take_spoken(frame, 9, "skip", peers.SPOKEN_FRONT) == 7
    assert later == [("offer", ()),
                     ("to drive", ("skip", peers.SPOKEN_FRONT))]
    later.clear()
    assert MainFrame.take_spoken(frame, 7, "hello", peers.SPOKEN_LOCK) is True
    assert later[1] == ("to drive", ("hello", peers.SPOKEN_LOCK))


# ---- the listener -----------------------------------------------------------

class ListenerSpeaker:
    heard = True

    def __init__(self):
        self.said = []
        self.held = False
        self.volumes = []

    def say(self, text, volume=1.0):
        self.said.append(text)
        self.volumes.append(volume)

    def say_and_wait(self, text, timeout=60):
        self.said.append(text)
        return self.heard

    def silence(self):
        pass

    def hold(self):
        self.held = True

    def release(self):
        self.held = False

    def prepare(self):
        pass


class LockService:
    model_ready = True

    def __init__(self):
        self.locked = True
        self.ended = []

    def end_lock(self, reason=listen_lock.SPOKEN):
        self.ended.append(reason)
        self.locked = False


class Host:
    def __init__(self, takes=True):
        self.assistant = None
        self.takes = takes
        self.offered = []
        self.told = []

    def take_spoken(self, hwnd, text, how=peers.SPOKEN_FRONT):
        self.offered.append((hwnd, text, how))
        return self.takes

    def lock_state(self, hwnd, state):
        self.told.append((hwnd, state))
        return True

    notice_answer = None
    # What `say_line` answers, and each line it was given.
    says = True
    lines = []

    def say_line(self, hwnd, text):
        # A window that takes no words has gone, and says nothing either.
        if not self.takes:
            return None
        self.lines = self.lines + [(hwnd, text)]
        return self.says

    def show_notice(self, hwnd, title, text, again):
        self.noticed = (hwnd, title, text, again)
        return self.notice_answer


class Awake:
    def __init__(self):
        self.holding = False

    def hold(self):
        self.holding = True

    def release(self):
        self.holding = False


class Reader:
    """The screen reader: none running unless `running`."""

    def __init__(self):
        self.silenced = 0
        self.running = False
        self.said = []

    def silence(self):
        self.silenced += 1

    def say(self, text, wait=False):
        if self.running:
            self.said.append((text, wait))
        return self.running


def switched_on(listener, pending=False):
    voice = SimpleNamespace(events=[])
    voice.listening = lambda: voice.events.append("listening")
    voice.nothing = lambda: voice.events.append("nothing")
    voice.approvals = SimpleNamespace(
        pending=pending, mic_opened=lambda: voice.events.append("mic open"),
        mic_closed=lambda: voice.events.append("mic closed"))
    voice.heard = lambda text, locked=False: voice.events.append(
        ("heard locked" if locked else "heard", text))
    listener.host.assistant = SimpleNamespace(voice=voice)
    listener._assistant_on = True


@pytest.fixture
def listener(app, monkeypatch, saved_settings):
    saved_settings[settings.VOICE_INPUT] = True
    # Two other Claudio processes, with windows on Hydra and Dial.
    monkeypatch.setattr(voice_listener.peers, "find", lambda: [1234, 5678])
    monkeypatch.setattr(voice_listener.peers, "windows", lambda pid: {
        1234: [{"hwnd": 99, "name": "Hydra"}],
        5678: [{"hwnd": 77, "name": "Dial"}]}[pid])
    monkeypatch.setattr(voice_listener.sounds, "play_full", lambda _cue: 0)
    built = VoiceListener(Host())
    built.speaker = ListenerSpeaker()
    built._service = LockService()
    built._awake = Awake()
    built._reader = Reader()
    # On unless a test turns it off: `lock_starting` turns it on itself.
    built._locked = True
    return built


def in_front(monkeypatch, front):
    monkeypatch.setattr(voice_listener, "_claudio_window_in_front",
                        lambda: front)


def test_the_lock_holds_to_the_window_in_front_and_keeps_the_pc_awake(
        listener, monkeypatch):
    monkeypatch.setattr(voice_listener.mic_mute, "follow",
                        lambda callback: None)
    in_front(monkeypatch, Window(os.getpid(), 99))
    try:
        assert listener.lock_starting() == "voice_lock_on"
        assert listener._talking_to == Window(os.getpid(), 99)
        assert listener._awake.holding
    finally:
        listener._lock_over.set()


def test_the_lock_learns_the_projects_name_and_the_open_ones(listener):
    listener._talking_to = Window(1234, 99)
    listener.lock_ready()
    assert listener._talking_name == "Hydra"
    assert listener.lock_hotwords() == "Dial, Hydra"


def test_every_lock_explains_itself_until_switched_off(listener):
    listener.lock_ready()
    assert "is for headphones" in listener.speaker.said[0]
    listener.speaker.said = []
    listener.lock_ready()
    assert "is for headphones" in listener.speaker.said[0]
    listener.speaker.said = []
    settings.LOCK_EXPLAIN.save(False)
    listener.lock_ready()
    assert listener.speaker.said == []


def test_nowhere_in_front_and_no_assistant_refuses_the_lock(listener,
                                                            monkeypatch):
    in_front(monkeypatch, None)
    assert listener.lock_starting() is None
    assert not listener._awake.holding


def test_speech_silences_the_screen_reader_for_a_window(listener):
    listener._talking_to = Window(os.getpid(), 99)
    assert listener.lock_speech() == Window(os.getpid(), 99)
    assert listener._reader.silenced == 1 and listener.speaker.held


def test_a_question_the_assistant_asked_takes_the_next_words(listener):
    switched_on(listener, pending=True)
    listener._talking_to = Window(os.getpid(), 99)
    assert listener.lock_speech() == ASSISTANT


def test_what_is_heard_goes_where_it_was_going_whatever_is_in_front(
        listener, monkeypatch):
    in_front(monkeypatch, Window(os.getpid(), 55))
    listener._lock_heard("check the kitchen", Window(os.getpid(), 99))
    assert settle(lambda: listener.host.offered)
    assert listener.host.offered == [(99, "check the kitchen",
                                      peers.SPOKEN_LOCK)]


def test_a_peer_window_is_told_it_was_the_lock(listener, monkeypatch):
    sent = []
    monkeypatch.setattr(voice_listener.peers, "send_prompt",
                        lambda *args: sent.append(args) or True)
    listener._lock_heard("check the kitchen", Window(1234, 99))
    assert settle(lambda: sent)
    assert sent == [(1234, 99, "check the kitchen", peers.SPOKEN_LOCK)]


def test_the_locks_messages_reach_windows_in_the_order_they_were_made(
        listener, monkeypatch):
    sent = []

    def send_prompt(pid, hwnd, text, how):
        if text == "first":
            time.sleep(0.1)     # a window slow to answer
        sent.append(text)
        return True

    monkeypatch.setattr(voice_listener.peers, "send_prompt", send_prompt)
    monkeypatch.setattr(voice_listener.peers, "lock_state",
                        lambda pid, hwnd, state: sent.append(state))
    listener._talking_to = Window(1234, 99)
    listener._lock_heard("first", Window(1234, 99))
    listener._talk_to(Window(5678, 77))
    listener._lock_heard("second", Window(5678, 77))
    assert settle(lambda: len(sent) == 4)
    assert sent == ["first", "away", "on", "second"]


def test_saying_stop_listening_ends_it_and_sends_nothing(listener):
    listener._lock_heard("Stop. Stop listening.",
                         Window(os.getpid(), 99))
    assert listener._service.ended == [listen_lock.SPOKEN]
    assert listener.host.offered == []


def test_nothing_is_sent_while_talking_to_nothing(listener):
    listener._lock_heard("check the kitchen", None)
    assert listener.host.offered == []
    assert listener.speaker.said == [voice_listener.NOWHERE]


def test_the_window_closing_ends_the_lock_and_says_so(listener, monkeypatch):
    monkeypatch.setattr(voice_listener.wx, "CallAfter", lambda f, *a: f(*a))
    listener.host.takes = False
    listener._talking_to = Window(os.getpid(), 99)
    listener._talking_name = "Hydra"
    listener._lock_heard("check the kitchen",
                         Window(os.getpid(), 99))
    assert settle(lambda: listener._service.ended == [listen_lock.CLOSED])
    listener._lock_ended(listen_lock.CLOSED, None)
    assert not listener._locked
    assert settle(lambda: listener.speaker.said)
    assert listener.speaker.said == [
        "Hydra has closed, so listening has stopped."]


def test_the_window_closing_is_noticed_without_waiting_for_words(
        listener, monkeypatch):
    monkeypatch.setattr(voice_listener, "LOCK_WATCH_S", 0.01)
    monkeypatch.setattr(voice_listener.foreground, "window_exists", lambda h: False)
    listener._talking_to = Window(1234, 99)
    over = voice_listener.threading.Event()
    voice_listener.threading.Thread(target=listener._watch_lock,
                                    args=(over,), daemon=True).start()
    assert settle(lambda: listener._service.ended == [listen_lock.CLOSED])


def test_the_lock_ticks_only_after_a_quiet_spell(listener, monkeypatch):
    played = []
    monkeypatch.setattr(voice_listener, "LOCK_WATCH_S", 0.01)
    monkeypatch.setattr(voice_listener, "LOCK_TICK_S", 0.05)
    monkeypatch.setattr(voice_listener.sounds, "play_full", played.append)
    listener.speaker.speaking = True
    listener._talking_to = ASSISTANT
    listener._lock_still_at = time.monotonic()
    over = voice_listener.threading.Event()
    voice_listener.threading.Thread(target=listener._watch_lock,
                                    args=(over,), daemon=True).start()
    try:
        time.sleep(0.15)
        assert played == []
        listener.speaker.speaking = False
        assert settle(lambda: "voice_lock_listening" in played)
    finally:
        over.set()

def test_a_peer_window_gone_stops_sending_rather_than_go_to_the_assistant(
        listener):
    switched_on(listener)
    listener._talking_to = Window(1234, 99)
    listener._offered(None, "delete the branch", peers.SPOKEN_LOCK)
    assert listener._service.ended == [listen_lock.CLOSED]
    assert ("heard locked", "delete the branch") \
        not in listener.host.assistant.voice.events


def test_the_lock_ending_lets_the_pc_sleep_and_says_why_when_idle(
        listener, saved_settings):
    saved_settings[settings.LOCK_IDLE] = 30
    listener._awake.hold()
    listener._talking_to = ASSISTANT
    listener.lock_ended(listen_lock.IDLE, None)
    assert not listener._awake.holding
    listener._lock_ended(listen_lock.IDLE, None)
    assert not listener._locked
    assert settle(lambda: listener.speaker.said)
    assert listener.speaker.said == [
        "Stopped listening: nothing was said for 30 minutes."]


def test_a_window_hears_the_locks_own_lines_from_its_screen_reader(
        listener, monkeypatch):
    monkeypatch.setattr(voice_listener.channels, "READER_TAKES_LINES", True)
    listener._reader.running = True
    listener._talking_to = Window(os.getpid(), 99)
    listener.lock_ready()
    assert listener._reader.said and listener._reader.said[0][1] is True
    assert listener.speaker.said == []


def test_where_the_reader_takes_no_lines_the_window_gives_them(
        listener, monkeypatch):
    # VoiceOver reads only the app in front, so the window posts the line.
    monkeypatch.setattr(voice_listener.channels, "READER_TAKES_LINES", False)
    monkeypatch.setattr(voice_listener.screen_reader, "reading_time",
                        lambda text: 0)
    listener._reader.running = True
    listener._talking_to = Window(os.getpid(), 99)
    listener.lock_ready()
    assert listener.host.lines and listener.host.lines[0][0] == 99
    assert listener._reader.said == []
    assert listener.speaker.said == []


def test_another_processs_window_is_asked_over_its_pipe(listener, monkeypatch):
    monkeypatch.setattr(voice_listener.channels, "READER_TAKES_LINES", False)
    asked = []
    monkeypatch.setattr(voice_listener.peers, "say_line",
                        lambda pid, hwnd, text: asked.append((pid, hwnd)) or True)
    assert listener._say_to("Listening.", Window(1234, 99))
    assert asked == [(1234, 99)]
    assert listener.speaker.said == []


def test_a_window_not_in_front_leaves_the_line_to_the_listeners_voice(
        listener, monkeypatch):
    monkeypatch.setattr(voice_listener.channels, "READER_TAKES_LINES", False)
    listener.host.says = False
    assert listener._say_to("Listening.", Window(os.getpid(), 99))
    assert listener.speaker.said == ["Listening."]


def test_the_assistant_hears_them_in_its_own_voice(listener):
    listener._reader.running = True
    listener.speaker.heard = True
    listener._talking_to = ASSISTANT
    listener.lock_ready()
    assert listener._reader.said == []
    assert "is for headphones" in listener.speaker.said[0]


# ---- switching ----------------------------------------------------------------

def switch(listener, said):
    """Say `said` to the lock and return what it answered."""
    listener.speaker.said = []
    listener._lock_heard(said, listener._talking_to)
    assert settle(lambda: listener.speaker.said)
    return listener.speaker.said[-1]


def test_muted_the_lock_sends_nothing_until_unmuted(listener, monkeypatch):
    monkeypatch.setattr(voice_listener.channels, "READER_TAKES_LINES", False)
    listener._talking_to = Window(1234, 99)
    sent = []
    monkeypatch.setattr(listener, "_lock_send",
                        lambda text, going_to: sent.append(text))
    lines = []
    monkeypatch.setattr(listener, "_post",
                        lambda job, *args: lines.append(args[0]))
    cues = []
    monkeypatch.setattr(voice_listener.sounds, "play_full", cues.append)
    listener._lock_heard("Mute.", listener._talking_to)
    listener._lock_heard("Delete the database.", listener._talking_to)
    listener._lock_heard("Talk to the assistant.", listener._talking_to)
    assert sent == []
    assert lines == ["Muted. Say unmute to carry on."]
    # Each thing said while muted is answered with a cue, never words: the
    # lock hears every remark in the room.
    assert cues.count("voice_lock_muted") == 2
    assert listener.speaker.said == []
    listener._lock_heard("Unmute.", listener._talking_to)
    listener._lock_heard("What time is it?", listener._talking_to)
    assert lines[-1] == "Unmuted."
    assert sent == ["What time is it?"]


def test_the_headset_mute_mutes_the_lock_too(listener, monkeypatch):
    listener._talking_to = Window(1234, 99)
    lines = []
    monkeypatch.setattr(listener, "_post",
                        lambda job, *args: lines.append(args[0]))
    listener._set_muted(True, "headset")
    listener._set_muted(True, "headset")
    assert listener._lock_muted and lines == ["Muted."]
    listener._set_muted(False, "headset")
    assert not listener._lock_muted and lines[-1] == "Unmuted."


def test_muted_talking_stops_nothing_and_plays_no_cue(listener, monkeypatch):
    listener._talking_to = Window(1234, 99)
    listener._lock_muted = True
    cues = []
    monkeypatch.setattr(voice_listener.sounds, "play_full", cues.append)
    assert listener.lock_speech() == Window(1234, 99)
    assert cues == []


def test_the_lock_ending_unmutes_it(listener):
    listener._lock_muted = True
    listener._lock_ended("key", None)
    assert not listener._lock_muted


def test_talk_to_a_project_switches_to_its_window(listener):
    listener._talking_to = ASSISTANT
    assert switch(listener, "Talk to Hydro.") == "Talking to Hydra."
    assert listener._talking_to == Window(1234, 99)
    assert listener.host.offered == []


def test_talk_to_the_assistant_and_back(listener):
    switched_on(listener)
    listener._talking_to, listener._talking_name = Window(1234, 99), "Hydra"
    assert switch(listener, "Talk to the assistant.") == \
        "Talking to the assistant."
    assert listener._talking_to == ASSISTANT
    assert switch(listener, "Which project?") == "Talking to the assistant."
    assert switch(listener, "Back to Dial.") == "Talking to Dial."


def test_the_assistant_switched_off_cannot_be_talked_to(listener):
    listener._talking_to, listener._talking_name = Window(1234, 99), "Hydra"
    assert "still talking to Hydra" in switch(listener,
                                              "Talk to the assistant.")
    assert listener._talking_to == Window(1234, 99)


def test_a_name_that_is_not_open_lists_the_ones_that_are(listener):
    listener._talking_to = ASSISTANT
    answer = switch(listener, "Talk to the kitchen.")
    assert answer == ("No open project is called the kitchen. Open projects "
                      "are Dial and Hydra.")
    assert listener._talking_to == ASSISTANT


def test_a_longer_request_is_a_prompt_not_a_switch(listener):
    listener._lock_heard("talk to me about the hallway sensor",
                         Window(os.getpid(), 99))
    assert settle(lambda: listener.host.offered)
    assert listener.host.offered == [
        (99, "talk to me about the hallway sensor", peers.SPOKEN_LOCK)]


def test_switch_to_what_is_not_a_project_is_a_prompt(listener, monkeypatch):
    monkeypatch.setattr(voice_listener.wx, "CallAfter", lambda f, *a: f(*a))
    listener._talking_to = Window(os.getpid(), 99)
    listener._lock_heard("Switch to dark mode.", listener._talking_to)
    assert settle(lambda: listener.host.offered)
    assert listener.host.offered == [(99, "Switch to dark mode.",
                                      peers.SPOKEN_LOCK)]
    assert listener._talking_to == Window(os.getpid(), 99)


def test_switch_to_what_is_not_a_project_lists_them_for_the_assistant(
        listener):
    # The assistant cannot switch anything, so it is not asked.
    listener._talking_to = ASSISTANT
    answer = switch(listener, "Switch to dev window.")
    assert answer == ("No open project is called dev window. Open projects "
                      "are Dial and Hydra.")
    assert listener._talking_to == ASSISTANT


def test_a_window_is_told_when_the_lock_starts_and_stops_talking_to_it(
        listener):
    listener._talk_to(Window(os.getpid(), 99))
    listener._talk_to(ASSISTANT)
    listener._talk_to(Window(os.getpid(), 99))
    listener._lock_ended(listen_lock.STOPPED, None)
    assert settle(lambda: len(listener.host.told) == 4)
    # "away" while the lock talks to something else, "off" once it has ended.
    assert listener.host.told == [(99, "on"), (99, "away"), (99, "on"),
                                  (99, "off")]


def test_speech_is_let_go_when_it_ends_not_when_it_is_recognised(listener):
    switched_on(listener)
    listener._talking_to = Window(os.getpid(), 99)
    listener.lock_speech()
    listener.lock_quiet()
    assert not listener.speaker.held
    # The next remark has begun while the last is still being recognised.
    listener.lock_speech()
    listener._lock_heard("check the kitchen", listener._talking_to)
    assert listener.speaker.held
    mic = [e for e in listener.host.assistant.voice.events
           if e.startswith("mic")]
    assert mic == ["mic open", "mic closed", "mic open"]
    assert settle(lambda: len(listener.host.told) == 3)
    assert listener.host.told == [(99, "hearing"), (99, "quiet"),
                                  (99, "hearing")]


def test_the_lock_ending_mid_remark_lets_go_of_everything(listener):
    switched_on(listener)
    listener._talking_to = ASSISTANT
    listener.lock_speech()
    listener._lock_ended(listen_lock.KEY, None)
    assert not listener.speaker.held
    assert listener.host.assistant.voice.events[-2:] == ["mic closed",
                                                         "nothing"]


@pytest.mark.parametrize("reason, brought", [
    (listen_lock.SPOKEN, True), (listen_lock.IDLE, True),
    (listen_lock.KEY, True), (listen_lock.STOPPED, False),
    (listen_lock.CANCELLED, False)])
def test_the_lock_ending_brings_its_project_forward(listener, monkeypatch,
                                                    reason, brought):
    forward = []
    monkeypatch.setattr(voice_listener, "_bring_forward", forward.append)
    switched_on(listener)
    listener._talking_to = Window(os.getpid(), 99)
    listener._lock_ended(reason, None)
    if brought:
        assert settle(lambda: forward == [99])
    else:
        time.sleep(0.1)
        assert forward == []


def test_the_lock_ending_on_the_assistant_moves_nothing(listener,
                                                        monkeypatch):
    forward = []
    monkeypatch.setattr(voice_listener, "_bring_forward", forward.append)
    switched_on(listener)
    listener._talking_to = ASSISTANT
    listener._lock_ended(listen_lock.SPOKEN, None)
    time.sleep(0.1)
    assert forward == []

# ---- names --------------------------------------------------------------------

def test_names_are_matched_as_they_sound():
    from voice import lock_targets

    names = ["Hydra", "Access Caster", "Dial"]
    assert lock_targets.match("hydro", names) == ["Hydra"]
    assert lock_targets.match("access caster", names) == ["Access Caster"]
    assert lock_targets.match("the kitchen", names) == []
    assert lock_targets.match("dial", names) == ["Dial"]


def test_switch_requests_are_only_the_whole_utterance():
    assert commands.switch("Okay, talk to Hydra.") == (
        commands.PROJECT, "hydra")
    assert commands.switch("Go back to Dial.") == (
        commands.OPEN_PROJECT, "dial")
    assert commands.switch("Switch to dark mode.") == (
        commands.OPEN_PROJECT, "dark mode")
    assert commands.switch("switch to the voice assistant") == (
        commands.ASSISTANT, None)
    assert commands.switch("Who am I talking to?") == (
        commands.WHICH, None)
    assert commands.switch("talk to me about the hallway sensor") is None
    assert commands.switch("check the kitchen") is None


# ---- the lock's dialog ------------------------------------------------------------

def test_every_lock_in_a_window_is_explained_in_a_dialog_there(listener):
    listener.host.notice_answer = (True, True)
    listener._talking_to = Window(os.getpid(), 99)
    assert listener.lock_ready() is True
    hwnd, title, text, again = listener.host.noticed
    assert (hwnd, title) == (99, "Listen lock")
    assert text == voice_listener.LOCK_NOTICE
    assert again == voice_listener.LOCK_NOTICE_AGAIN
    assert listener.speaker.said == [] and listener._reader.said == []
    listener.host.noticed = None
    assert listener.lock_ready() is True
    assert listener.host.noticed is not None


def test_unticking_the_box_stops_the_dialog_even_on_cancel(listener):
    listener.host.notice_answer = (False, False)
    listener._talking_to = Window(os.getpid(), 99)
    assert listener.lock_ready() is False
    listener.host.noticed = None
    assert listener.lock_ready() is True
    assert listener.host.noticed is None


def test_a_peer_window_shows_the_dialog_itself(listener, monkeypatch):
    shown = []
    monkeypatch.setattr(voice_listener.peers, "show_notice",
                        lambda *args: shown.append(args) or (True, True))
    listener._talking_to = Window(1234, 99)
    assert listener.lock_ready() is True
    assert shown and shown[0][:3] == (1234, 99, "Listen lock")


def test_a_window_that_cannot_show_it_hears_it_instead(listener, monkeypatch):
    monkeypatch.setattr(voice_listener.peers, "show_notice", lambda *a: None)
    listener._talking_to = Window(1234, 99)
    assert listener.lock_ready() is True
    assert "is for headphones" in listener.speaker.said[0]


def test_a_lock_ended_while_windows_were_asked_for_shows_no_notice(
        listener, monkeypatch):
    shown = []
    monkeypatch.setattr(voice_listener.peers, "show_notice",
                        lambda *args: shown.append(args) or (True, True))
    listener._talking_to = Window(1234, 99)
    listener._locked = False
    assert listener.lock_ready() is False
    assert shown == []
    assert listener.speaker.said == []


@pytest.mark.parametrize("ticked", [True, False])
def test_the_frame_reports_the_button_and_the_box(app, monkeypatch, ticked):
    from ui import main_frame
    from ui.main_frame import MainFrame

    class Dialog:
        shown = []

        def __init__(self, parent, text, title, style):
            Dialog.shown.append((title, text))

        def SetOKCancelLabels(self, ok, cancel):
            self.labels = (ok, cancel)

        def ShowCheckBox(self, label, checked):
            Dialog.shown.append((label, checked))

        def ShowModal(self):
            return main_frame.wx.ID_OK

        def IsCheckBoxChecked(self):
            return ticked

        def Destroy(self):
            pass

    monkeypatch.setattr(main_frame.wx, "RichMessageDialog", Dialog)
    monkeypatch.setattr(main_frame.wx, "CallAfter", lambda f, *a: f(*a))
    frame = SimpleNamespace(_hwnd=7)
    assert (MainFrame.show_notice(frame, 7, "Listen lock", "Read me.",
                                  "Show again") == (True, ticked))
    assert Dialog.shown == [("Listen lock", "Read me."), ("Show again", True)]
    assert MainFrame.show_notice(frame, 8, "Listen lock", "Read me.",
                                 "Show again") is None


def test_a_notice_withdrawn_before_it_opens_is_never_shown(app, monkeypatch):
    from ui import main_frame
    from ui.main_frame import MainFrame

    built = []
    monkeypatch.setattr(main_frame.wx, "RichMessageDialog",
                        lambda *args: built.append(args))
    frame = SimpleNamespace(_hwnd=7)

    def call_after(work, *args):
        # The lock ends between the request and the dialog opening.
        MainFrame.withdraw_notice(frame)
        work(*args)

    monkeypatch.setattr(main_frame.wx, "CallAfter", call_after)
    assert (MainFrame.show_notice(frame, 7, "Listen lock", "Read me.",
                                  "Show again") == (False, True))
    assert built == []


def _run_modal_loop(until, within=5):
    """Stand in for an open dialog's modal loop, which fires timers, until
    `until` holds something. On Windows wx.Yield fires none outside a running
    main loop, so messages are dispatched through a loop of its own."""
    deadline = time.monotonic() + within
    if sys.platform == "win32":
        loop = wx.GUIEventLoop()
        _active = wx.EventLoopActivator(loop)

        def pump():
            while loop.Pending():
                loop.Dispatch()
    else:
        pump = wx.Yield
    while not until and time.monotonic() < deadline:
        pump()
        time.sleep(0.01)


@windows_only
def test_a_notice_nobody_answers_is_cancelled_when_the_asker_gives_up(
        app, monkeypatch):
    from ui import main_frame
    from ui.main_frame import MainFrame

    cancelled = []

    class Dialog:
        def __init__(self, *_args):
            pass

        def SetOKCancelLabels(self, *_labels):
            pass

        def ShowCheckBox(self, *_args):
            pass

        def ShowModal(self):
            _run_modal_loop(cancelled)
            return wx.ID_CANCEL

        def IsCheckBoxChecked(self):
            return True

        def Destroy(self):
            pass

    monkeypatch.setattr(main_frame.wx, "RichMessageDialog", Dialog)
    monkeypatch.setattr(main_frame.wx, "CallAfter", lambda f, *a: f(*a))
    monkeypatch.setattr(main_frame.notices, "log_front", lambda _title: None)
    monkeypatch.setattr(main_frame, "_cancel_notice", cancelled.append)
    monkeypatch.setattr(main_frame.peers, "NOTICE_TIMEOUT", 0.05)
    frame = SimpleNamespace(_hwnd=7)
    assert (MainFrame.show_notice(frame, 7, "Listen lock", "Read me.",
                                  "Show again") == (False, True))
    assert cancelled == ["Listen lock"]


def test_the_lock_ending_withdraws_its_notice(app):
    # Ended by its key while the notice is open, the notice would otherwise
    # stay up with a Start listening that starts nothing.
    import peers

    frame, lock = window()
    frame.transcript.end_quiet = lambda: None
    lock.state(7, peers.LOCK_OFF)
    assert "notice withdrawn" in frame.calls


def test_a_withdrawn_notice_is_cancelled_while_open(app, monkeypatch):
    from types import SimpleNamespace

    from ui import main_frame
    from ui.main_frame import MainFrame

    cancelled = []
    frame = SimpleNamespace(_hwnd=7, _notice_withdrawn=None)

    class Dialog:
        def __init__(self, *args):
            pass

        def SetOKCancelLabels(self, *args):
            pass

        def ShowCheckBox(self, *args):
            pass

        def ShowModal(self):
            # The lock ends while the notice is open, and the watch sees it.
            MainFrame.withdraw_notice(frame)
            _run_modal_loop(cancelled)
            return main_frame.wx.ID_CANCEL

        def IsCheckBoxChecked(self):
            return True

        def Destroy(self):
            pass

    monkeypatch.setattr(main_frame.wx, "RichMessageDialog", Dialog)
    monkeypatch.setattr(main_frame.wx, "CallAfter", lambda f, *a: f(*a))
    monkeypatch.setattr(main_frame.notices, "log_front", lambda _title: None)
    monkeypatch.setattr(main_frame.notices, "cancel", cancelled.append)
    monkeypatch.setattr(main_frame, "_NOTICE_WATCH_MS", 10)
    assert (MainFrame.show_notice(frame, 7, "Listen lock", "Read me.",
                                  "Show again") == (False, True))
    assert cancelled == ["Listen lock"]
