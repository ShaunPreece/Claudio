"""Voice input: where spoken words go, the offer to download the speech
model, and the one line that says the key exists, without a microphone, a
model or a window.

The listener is the half of voice that must work with no assistant at all,
so most of these set `host.assistant` to None on purpose.
"""

import os
import time
from types import SimpleNamespace

import pytest

import peers
import settings
from helpers import settle
from ui import voice_listener
from ui.voice_listener import ASSISTANT, Behind, VoiceListener, Window
from voice import keys


class FakeSpeaker:
    def __init__(self):
        self.said = []

    def say(self, text):
        self.said.append(text)

    def silence(self):
        pass

    def hold(self):
        pass

    def prepare(self):
        pass

    def release(self):
        pass


def fake_assistant(pending=False):
    voice = SimpleNamespace(
        heard=lambda text, locked=False: voice.events.append(
            ("heard locked" if locked else "heard", text)),
        nothing=lambda: voice.events.append(("nothing", None)),
        listening=lambda: voice.events.append(("listening", None)),
        events=[],
        speaker=None,
        approvals=SimpleNamespace(pending=pending,
                                  mic_opened=lambda: None,
                                  mic_closed=lambda: None))
    return SimpleNamespace(voice=voice)


def switched_on(listener, pending=False):
    """The assistant's window, with the assistant switched on."""
    listener.host.assistant = fake_assistant(pending)
    listener._assistant_on = True


def window_only(listener):
    """The Assistant's window open, the Voice Assistant off."""
    listener.host.assistant = fake_assistant()
    listener._assistant_on = False


class FakeHost:
    def __init__(self, assistant=None, takes=True):
        self.assistant = assistant
        self.takes = takes
        self.offered = []
        self.notified = []
        self.told = []

    def take_spoken(self, hwnd, text, how=peers.SPOKEN_FRONT):
        self.offered.append((hwnd, text))
        return self.takes

    def lock_state(self, hwnd, state):
        self.told.append((hwnd, state))
        return True

    def notify(self, title, text):
        self.notified.append((title, text))


class FakeReader:
    def silence(self):
        pass


class FakeService:
    """The speech model, which may not be on this PC yet."""

    def __init__(self, ready=True, model="base.en"):
        self.model_ready = ready
        self.model = model
        self.fetched = 0

    def fetch_model(self):
        self.fetched += 1
        self.model_ready = True


@pytest.fixture
def listener(app, saved_settings, monkeypatch):
    saved_settings[settings.VOICE_INPUT] = True
    # Never the Claudio windows really open on this PC.
    monkeypatch.setattr(voice_listener.peers, "find", lambda: [])
    built = VoiceListener(FakeHost())
    built.speaker = FakeSpeaker()
    built._service = FakeService()
    built._reader = FakeReader()
    return built


def in_front(monkeypatch, window):
    monkeypatch.setattr(voice_listener, "_claudio_window_in_front",
                        lambda: window)


# ---- where the words are going, decided as the microphone opens ----------

def test_a_claudio_window_in_front_takes_the_words(listener, monkeypatch):
    in_front(monkeypatch, Window(321, 99))
    assert listener._destination() == Window(321, 99)
    assert listener._listening() == "voice_start"


def test_no_window_in_front_goes_to_the_assistant(listener, monkeypatch):
    switched_on(listener)
    in_front(monkeypatch, None)
    assert listener._destination() == ASSISTANT
    assert listener._listening() == "voice_start_assistant"


def test_the_two_destinations_have_different_cues():
    assert voice_listener.CUES[Window] != voice_listener.CUES[voice_listener.Assistant]


def test_no_window_and_no_assistant_refuses_rather_than_recording(
        listener, monkeypatch):
    in_front(monkeypatch, None)
    assert listener._destination() is None
    # None keeps the microphone shut: see voice.service.VoiceService.
    assert listener._listening() is None
    assert "turn on the Voice Assistant" in listener.speaker.said[0]


def test_the_assistant_open_with_its_voice_off_is_not_the_voice_assistant(
        listener, monkeypatch):
    # Pressed from another app, the words would otherwise be answered aloud
    # by a window the user switched the assistant off in.
    window_only(listener)
    in_front(monkeypatch, None)
    assert listener._destination() is None
    assert listener._listening() is None
    assert "turn on the Voice Assistant" in listener.speaker.said[0]


def test_a_window_gone_with_the_assistant_off_is_not_answered_by_it(listener):
    window_only(listener)
    listener.host.takes = False
    listener._going_to = Window(os.getpid(), 99)
    listener._heard("hello")
    assert listener.host.assistant.voice.events == []
    assert "nowhere to send" in listener.speaker.said[0]


def test_the_assistant_in_front_with_its_voice_off_takes_the_words(
        listener, monkeypatch):
    window_only(listener)
    in_front(monkeypatch, Window(os.getpid(), 99))
    assert listener._destination() == Window(os.getpid(), 99)


def test_a_question_the_assistant_asked_takes_its_answer_anywhere(
        listener, monkeypatch):
    switched_on(listener, pending=True)
    in_front(monkeypatch, Window(321, 99))
    assert listener._destination() == ASSISTANT


def test_voice_input_off_leaves_the_assistant_answering(
        listener, monkeypatch, saved_settings):
    saved_settings[settings.VOICE_INPUT] = False
    switched_on(listener)
    in_front(monkeypatch, Window(321, 99))
    assert listener._destination() == ASSISTANT


def test_voice_input_off_with_no_assistant_has_nowhere_to_go(
        listener, monkeypatch, saved_settings):
    saved_settings[settings.VOICE_INPUT] = False
    in_front(monkeypatch, Window(321, 99))
    assert listener._destination() is None


# ---- who the user is talking to -------------------------------------------

def open_windows(monkeypatch, hwnds):
    monkeypatch.setattr(voice_listener.foreground, "window_exists",
                        lambda hwnd: hwnd in hwnds)


def test_a_window_in_front_holds_its_reply_while_the_user_talks(
        listener, monkeypatch):
    # A reply arriving mid-sentence waits rather than being read over the
    # user, as it does from another app and under the lock.
    in_front(monkeypatch, Window(os.getpid(), 99))
    assert listener._listening() == "voice_start"
    listener._speech_ends()
    assert settle(lambda: listener.host.told == [(99, peers.LOCK_HEARING),
                                                 (99, peers.LOCK_QUIET)])


def test_the_assistant_hears_of_no_window(listener, monkeypatch):
    switched_on(listener)
    in_front(monkeypatch, None)
    assert listener._listening() == "voice_start_assistant"
    listener._speech_ends()
    time.sleep(0.1)
    assert listener.host.told == []


def test_from_another_app_the_words_go_to_the_project_not_the_assistant(
        listener, monkeypatch):
    switched_on(listener)
    in_front(monkeypatch, None)
    open_windows(monkeypatch, {99})
    listener._talking_to = Window(321, 99)
    assert listener._destination() == Behind(Window(321, 99))
    assert listener._listening() == "voice_start"


def test_a_project_window_that_took_the_words_is_talked_to_from_then_on(
        listener):
    listener._talking_to = Window(321, 99)
    listener._offered(True, "hello", peers.SPOKEN_FRONT, Window(654, 77))
    assert listener._talking_to == Window(654, 77)


def test_the_window_left_is_told_to_stop_reading_from_away(listener,
                                                          monkeypatch):
    told = []
    monkeypatch.setattr(voice_listener.peers, "lock_state",
                        lambda pid, hwnd, state: told.append((hwnd, state)))
    listener._talking_to = Window(321, 99)
    listener._talk_to(Window(654, 77))
    assert settle(lambda: told == [(99, peers.VOICE_MOVED)])


def test_a_dialog_that_turned_the_words_down_is_not_talked_to(listener):
    listener._talking_to = Window(321, 99)
    listener._offered(False, "hello", peers.SPOKEN_FRONT, Window(321, 55))
    assert listener._talking_to == Window(321, 99)


def test_the_assistants_own_window_is_not_a_project_to_talk_to(listener):
    listener._going_to = Window(os.getpid(), 99)
    listener._heard("hello")
    assert listener._talking_to is None


def test_a_project_talked_to_from_away_is_told_how_the_words_came(
        listener, monkeypatch):
    sent = []
    monkeypatch.setattr(voice_listener.peers, "send_prompt",
                        lambda *args: sent.append(args) or True)
    listener._going_to = Behind(Window(321, 99))
    listener._heard("check the tests")
    assert settle(lambda: sent)
    assert sent == [(321, 99, "check the tests", peers.SPOKEN_AWAY)]


def test_a_request_from_away_stays_a_voice_key_one_if_the_lock_starts(
        listener, monkeypatch):
    # `_switch` waits on `_project_windows`, which can take seconds; a lock
    # started meanwhile must not reroute words it did not hear.
    sent, outbox = [], []
    monkeypatch.setattr(voice_listener.peers, "send_prompt",
                        lambda *args: sent.append(args) or True)
    monkeypatch.setattr(voice_listener.wx, "CallAfter", lambda f, *a: f(*a))
    # The outbox, run by hand, so the lock can start between a job being
    # posted and it running.
    monkeypatch.setattr(listener, "_post",
                        lambda job, *args: outbox.append((job, args)))
    listener._going_to = Behind(Window(321, 99))
    listener._heard("Switch to dark mode.")
    listener._locked = True
    while outbox:
        job, args = outbox.pop(0)
        job(*args)
    assert sent == [(321, 99, "Switch to dark mode.", peers.SPOKEN_AWAY)]


def test_a_project_closed_since_is_not_answered_by_the_assistant(listener):
    switched_on(listener)
    listener._offered(False, "delete the branch", peers.SPOKEN_AWAY,
                      Window(321, 99))
    assert ("heard", "delete the branch") \
        not in listener.host.assistant.voice.events
    assert listener.speaker.said == [voice_listener.PROJECT_GONE]


def test_a_closed_project_falls_back_to_the_assistant(listener, monkeypatch):
    switched_on(listener)
    in_front(monkeypatch, None)
    open_windows(monkeypatch, set())
    listener._talking_to = Window(321, 99)
    assert listener._destination() == ASSISTANT


def test_talking_to_the_assistant_takes_the_key_from_another_app(
        listener, monkeypatch):
    switched_on(listener)
    in_front(monkeypatch, None)
    listener._talking_to = ASSISTANT
    assert listener._destination() == ASSISTANT
    # A Claudio window in front still takes what is said there.
    in_front(monkeypatch, Window(321, 99))
    assert listener._destination() == Window(321, 99)


def test_claudio_first_asks_the_assistant_and_leaves_the_project(listener):
    switched_on(listener)
    listener._talking_to = Window(321, 99)
    listener._going_to = Behind(Window(321, 99))
    listener._heard("Hey Claudio, what time is it in Tokyo?")
    assert ("heard", "What time is it in Tokyo?") \
        in listener.host.assistant.voice.events
    assert listener._talking_to == Window(321, 99)


@pytest.mark.parametrize("said, heard", [
    ("Hey, Claudio, stop", "Stop"),
    ("Hey Claudio stop", "Stop"),
    ("Hey Claudio, repeat that.", "Repeat that."),
])
def test_a_command_after_hey_claudio_is_the_assistants(listener, said, heard):
    switched_on(listener)
    listener._going_to = Window(321, 99)
    listener._heard(said)
    assert ("heard", heard) in listener.host.assistant.voice.events
    assert listener.host.offered == []


def test_hey_claudio_talk_to_switches_project(listener, monkeypatch):
    switched_on(listener)
    monkeypatch.setattr(voice_listener.peers, "find", lambda: [1234])
    monkeypatch.setattr(voice_listener.peers, "windows",
                        lambda pid: [{"hwnd": 99, "name": "Hydra"}])
    listener._going_to = ASSISTANT
    listener._heard("Hey Claudio, talk to Hydra.")
    assert settle(lambda: listener._talking_to == Window(1234, 99))


@pytest.mark.parametrize("locked", [False, True])
def test_a_request_to_the_assistant_never_falls_back_to_a_project(
        listener, monkeypatch, locked):
    """"Switch to dark mode" is a prompt for the project it is said to, but
    not once it starts with Hey Claudio."""
    switched_on(listener)
    posted = []
    monkeypatch.setattr(listener, "_post",
                        lambda _job, *args: posted.append(args))
    going_to = Window(321, 99)
    if locked:
        listener._lock_heard("Hey Claudio, switch to dark mode.", going_to)
    else:
        listener._going_to = going_to
        listener._heard("Hey Claudio, switch to dark mode.")
    assert posted[-1][3] is ASSISTANT


@pytest.mark.parametrize("said", ["Hey Claudio, stop listening.",
                                  "Hey Claudio stop listening"])
def test_hey_claudio_stop_listening_ends_the_lock(listener, said):
    switched_on(listener)
    ended = []
    listener._service = SimpleNamespace(end_lock=lambda: ended.append(1),
                                        close=lambda: None)
    listener._lock_heard(said, Window(321, 99))
    assert ended == [1]


def test_with_the_assistant_off_a_command_after_hey_claudio_is_still_one():
    """The window it goes to must not send it to Claude as a message."""
    from voice import commands

    assert commands.wants_stop("Hey Claudio, stop")
    assert commands.read_back("Hey Claudio, repeat that.") == commands.REPEAT


def test_hey_claudio_alone_answers_and_sends_the_next_sentence(listener):
    switched_on(listener)
    listener._talking_to = Window(321, 99)
    said = []
    listener.say = said.append
    listener._going_to = Behind(Window(321, 99))
    listener._heard("Hey, Claudeio")
    assert said == [voice_listener.CALLED_REPLY]
    listener._going_to = Behind(Window(321, 99))
    listener._heard("What time is it in Tokyo?")
    assert ("heard", "What time is it in Tokyo?") \
        in listener.host.assistant.voice.events
    assert listener._talking_to == Window(321, 99)


def test_a_call_unanswered_in_time_lapses(listener, monkeypatch):
    switched_on(listener)
    listener.say = lambda text: None
    listener._going_to = Behind(Window(321, 99))
    listener._heard("Hey Claudio.")
    listener._called_at -= voice_listener.ANSWER_CALL_WITHIN_S + 1
    assert listener._for_claudio("What time is it?") is None


def test_claudio_first_with_the_assistant_off_goes_to_the_project(listener):
    window_only(listener)
    listener._going_to = Window(os.getpid(), 99)
    listener._heard("Hey Claudio, what time is it?")
    assert listener.host.offered == [(99, "Hey Claudio, what time is it?")]


def test_talk_to_works_with_the_voice_key(listener, monkeypatch):
    monkeypatch.setattr(voice_listener.peers, "find", lambda: [1234])
    monkeypatch.setattr(voice_listener.peers, "windows",
                        lambda pid: [{"hwnd": 99, "name": "Hydra"}])
    listener._going_to = ASSISTANT
    listener._heard("Talk to Hydra.")
    assert settle(lambda: listener._talking_to == Window(1234, 99))
    assert listener._talking_name == "Hydra"


def test_the_lock_started_from_another_app_talks_to_the_project(
        listener, monkeypatch):
    listener._awake = SimpleNamespace(hold=lambda: None, release=lambda: None)
    monkeypatch.setattr(voice_listener.mic_mute, "follow",
                        lambda callback: None)
    in_front(monkeypatch, None)
    open_windows(monkeypatch, {99})
    listener._talking_to = Window(os.getpid(), 99)
    try:
        assert listener.lock_starting() == "voice_lock_on"
        assert listener._talking_to == Window(os.getpid(), 99)
        assert settle(lambda: listener.host.told == [(99, peers.LOCK_ON)])
    finally:
        listener._lock_over.set()


@pytest.mark.parametrize("said, wanted", [
    ("Hey Claudio, what time is it in Tokyo?", "What time is it in Tokyo?"),
    ("Hey Claudio. Check my calendar.", "Check my calendar."),
    ("Hey, Cloudio, what time is it?", "What time is it?"),
    ("OK Claudia, remind me at six.", "Remind me at six."),
    ("Hay Claudio, check my email.", "Check my email."),
    ("Hey, Claude, you know what time is it?", "You know what time is it?"),
    ("Hey, Claudeio, what time is it?", "What time is it?"),
    ("Hi Klaudeo, read my email.", "Read my email."),
    ("Hey, cloud, what time is it?", None),
    ("Hey audio, what time is it?", None),
    ("Hey Clara, what time is it?", None),
    # A bare name is what Whisper writes into long recordings unasked.
    ("Claudio, what time is it in Tokyo?", None),
    ("Claudio, VoiceOver, Claudio, the paragraph.", None),
    ("Claudio's settings dialog clips the OK button.", None),
    ("Claudio should start faster.", None),
    ("Hey Claude Code is slow today.", None),
    ("Tell Claudio, hello.", None),
    ("Add a button that says Hey Claudio, stop.", None),
    ("I said hey Claudio what time is it", None),
    ("Claudio.", None),
    # Whatever follows, the commands included.
    ("Hey, Claudio, stop", "Stop"),
    ("Hey Claudio, repeat that.", "Repeat that."),
    ("Hey Claudio, talk to Hydra.", "Talk to Hydra."),
    ("Hey Claudio, stop listening.", "Stop listening."),
    # Said without a pause.
    ("Hey Claudio stop", "Stop"),
    ("Hey Claudio what time is it?", "What time is it?"),
    ("Hey Claudio's settings dialog is slow.", None),
    ("OK Claudio should start faster.", None),
])
def test_claudio_is_an_address_only_on_its_own_at_the_start(said, wanted):
    from voice import commands

    assert commands.claudio_request(said) == wanted


# ---- a project running a Self Drive ----------------------------------------

def test_a_drive_takes_the_words_from_the_app_it_drives(listener, monkeypatch):
    # The project talked to and the assistant are both passed over: "stop"
    # said in the target is for the drive.
    switched_on(listener)
    in_front(monkeypatch, None)
    open_windows(monkeypatch, {99, 77})
    listener._talking_to = Window(654, 77)
    listener.drive_changed(321, 99, True)
    assert listener._destination() == Behind(Window(321, 99))
    assert listener._listening() == "voice_start"


def test_a_drive_takes_the_words_from_another_claudio_window(listener,
                                                             monkeypatch):
    open_windows(monkeypatch, {99, 77})
    in_front(monkeypatch, Window(654, 77))
    listener.drive_changed(321, 99, True)
    assert listener._destination() == Behind(Window(321, 99))


def test_the_driving_window_in_front_takes_them_as_in_front(listener,
                                                            monkeypatch):
    open_windows(monkeypatch, {99})
    in_front(monkeypatch, Window(321, 99))
    listener.drive_changed(321, 99, True)
    assert listener._destination() == Window(321, 99)


def test_a_drive_that_ended_no_longer_takes_the_words(listener, monkeypatch):
    switched_on(listener)
    in_front(monkeypatch, None)
    open_windows(monkeypatch, {99})
    listener.drive_changed(321, 99, True)
    listener.drive_changed(321, 99, False)
    assert listener._destination() == ASSISTANT


def test_the_latest_drive_started_takes_the_words(listener, monkeypatch):
    in_front(monkeypatch, None)
    open_windows(monkeypatch, {99, 77})
    listener.drive_changed(321, 99, True)
    listener.drive_changed(654, 77, True)
    assert listener._destination() == Behind(Window(654, 77))
    listener.drive_changed(654, 77, False)
    assert listener._destination() == Behind(Window(321, 99))


def test_a_window_closed_mid_drive_is_forgotten(listener, monkeypatch):
    switched_on(listener)
    in_front(monkeypatch, None)
    open_windows(monkeypatch, set())
    listener.drive_changed(321, 99, True)
    assert listener._destination() == ASSISTANT
    assert listener._driving == []


def test_a_drive_is_told_of_through_the_peers_pipe(listener, monkeypatch):
    monkeypatch.setattr(peers, "_drive_news", listener.drive_changed)
    assert peers._tell_drive({"pid": 321, "hwnd": 99, "on": True})
    assert listener._driving == [Window(321, 99)]
    assert not peers._tell_drive({"pid": 321, "hwnd": "99", "on": True})


# ---- with no project spoken to yet ------------------------------------------

def nearest(monkeypatch, open_projects, front_first):
    """`open_projects` as [(Window, name)], `front_first` their handles in
    the order the windows are on screen."""
    monkeypatch.setattr(VoiceListener, "_project_windows",
                        lambda self: list(open_projects))
    monkeypatch.setattr(
        voice_listener.foreground, "nearest_front",
        lambda handles: next((h for h in front_first if h in handles), None))


def test_no_project_spoken_to_goes_to_the_one_in_front_last(listener,
                                                            monkeypatch):
    switched_on(listener)
    in_front(monkeypatch, None)
    nearest(monkeypatch, [(Window(321, 99), "Hydra"),
                          (Window(654, 77), "Dial")], [77, 99])
    assert listener._destination() == Behind(Window(654, 77))


def test_a_closed_project_gives_way_to_the_one_in_front_last(listener,
                                                             monkeypatch):
    switched_on(listener)
    in_front(monkeypatch, None)
    open_windows(monkeypatch, {77})
    listener._talking_to = Window(321, 99)
    nearest(monkeypatch, [(Window(654, 77), "Dial")], [77])
    assert listener._destination() == Behind(Window(654, 77))


def test_the_assistant_answers_only_with_no_project_open(listener,
                                                         monkeypatch):
    switched_on(listener)
    in_front(monkeypatch, None)
    nearest(monkeypatch, [], [])
    assert listener._destination() == ASSISTANT


def test_nothing_open_and_no_assistant_says_so(listener, monkeypatch):
    in_front(monkeypatch, None)
    nearest(monkeypatch, [], [])
    assert listener._listening() is None
    assert listener.speaker.said == [voice_listener.NOTHING_TO_TALK_TO]


def test_a_project_spoken_to_from_away_is_talked_to_from_then_on(listener):
    listener._offered(True, "hello", peers.SPOKEN_AWAY, Window(321, 99))
    assert listener._talking_to == Window(321, 99)


# ---- and then where they actually go ---------------------------------------

def test_a_window_of_this_process_is_sent_to_directly(listener):
    listener._going_to = Window(os.getpid(), 99)
    listener._heard("hello")
    assert listener.host.offered == [(99, "hello")]


def test_a_window_that_has_gone_falls_back_to_the_assistant(listener):
    switched_on(listener)
    listener.host.takes = False
    listener._going_to = Window(os.getpid(), 99)
    listener._heard("hello")
    assert ("heard", "hello") in listener.host.assistant.voice.events


def test_a_window_that_has_gone_with_no_assistant_says_so(listener):
    listener.host.takes = False
    listener._going_to = Window(os.getpid(), 99)
    listener._heard("hello")
    assert "nowhere to send" in listener.speaker.said[0]


def test_a_peer_window_that_does_not_answer_keeps_the_words(listener):
    # Not handed to the assistant instead: words meant for a project could
    # do something there that was never asked for.
    switched_on(listener)
    listener._offered(None, "delete the branch")
    assert ("heard", "delete the branch") \
        not in listener.host.assistant.voice.events
    assert "did not answer" in listener.speaker.said[0]


def test_a_window_that_takes_no_prompts_hands_over_to_the_assistant(listener):
    switched_on(listener)
    listener._offered(False, "hello")
    assert ("heard", "hello") in listener.host.assistant.voice.events


def test_a_dialog_in_another_window_with_no_assistant_says_so(listener):
    listener._offered(False, "hello")
    assert listener.speaker.said == [voice_listener.DIALOG_IN_FRONT]


def test_a_dialog_of_this_process_with_no_assistant_says_so(listener, monkeypatch):
    monkeypatch.setattr(voice_listener.foreground, "window_exists", lambda hwnd: True)
    listener.host.takes = False
    listener._going_to = Window(os.getpid(), 99)
    listener._heard("hello")
    assert listener.speaker.said == [voice_listener.DIALOG_IN_FRONT]


def test_nothing_heard_reaches_an_assistant_that_was_not_the_target(listener):
    # Its window drops what Claude wrote while the microphone was open, so a
    # recording that went elsewhere still has to tell it the key is over.
    switched_on(listener)
    listener._idle()
    assert ("nothing", None) in listener.host.assistant.voice.events


def test_nothing_heard_with_no_assistant_is_harmless(listener):
    listener._idle()
    assert listener.speaker.said == []


# ---- the download nobody asked for -----------------------------------------

def test_the_first_press_offers_the_download_and_fetches_nothing(listener):
    listener._service = FakeService(ready=False)
    assert listener._model_wanted() is False
    assert listener._service.fetched == 0
    assert "megabyte download" in listener.speaker.said[0]


def test_the_offer_names_the_chosen_models_size(listener):
    listener._service = FakeService(ready=False, model="small.en")
    listener._model_wanted()
    assert "a 480 megabyte download" in listener.speaker.said[0]


def test_the_next_press_is_the_yes(listener):
    listener._service = FakeService(ready=False)
    listener._model_wanted()
    assert listener._model_wanted() is False   # downloading, not recording
    assert listener._service.fetched == 1


def test_an_offer_gone_stale_is_made_again_rather_than_acted_on(
        listener, monkeypatch):
    listener._service = FakeService(ready=False)
    listener._model_wanted()
    later = time.monotonic() + voice_listener.OFFER_S + 1
    monkeypatch.setattr(voice_listener, "time",
                        SimpleNamespace(monotonic=lambda: later,
                                        sleep=time.sleep))
    assert listener._model_wanted() is False
    assert listener._service.fetched == 0
    assert len(listener.speaker.said) == 2


def test_a_model_already_here_records_at_once(listener):
    assert listener._model_wanted() is True
    assert listener.speaker.said == []


def test_pressing_during_the_download_says_so(listener):
    listener._service = FakeService(ready=False)
    listener._model_wanted()
    listener._model_wanted()
    listener.speaker.said.clear()
    assert listener._model_wanted() is False
    assert "still downloading" in listener.speaker.said[0]


def test_a_download_that_failed_can_be_asked_for_again(listener):
    listener._service = FakeService(ready=False)
    listener._model_wanted()
    listener._model_wanted()
    listener._failed("The model could not be loaded.")
    listener._service.model_ready = False
    listener.speaker.said.clear()
    assert listener._model_wanted() is False
    assert "megabyte download" in listener.speaker.said[0]


# ---- the one line that says the key exists ---------------------------------

def _window(said, launcher=False, assistant_window=False,
            voice_input=True, assistant=False):
    """A stand-in for a window, with the members `_voice_input_notice` and
    `speak_held_welcome` use: building a real frame starts an engine.
    `said` is the `saved_settings` fixture."""
    from ui import main_frame as frame_module

    said[settings.VOICE_INPUT] = voice_input
    said[settings.ASSISTANT] = assistant
    frame = SimpleNamespace(
        launcher=launcher, voice=object() if assistant_window else None,
        _voice_notice=None, _welcome_msg=None, _welcome_lead="",
        remote=SimpleNamespace(ended_notice=""),
        transcript=SimpleNamespace(announce=lambda text: None,
                                   focus_input=lambda: None))
    frame.notice = lambda: frame_module.MainFrame._voice_input_notice(frame)

    def speak():
        frame._welcome_msg = "Welcome. " + frame.notice()
        frame_module.MainFrame.speak_held_welcome(frame, focus=False)

    frame.speak = speak
    return frame


def _notice(said, **kwargs):
    """The line a new window's welcome would end with, the welcome spoken."""
    frame = _window(said, **kwargs)
    line = frame.notice()
    frame.speak()
    return line


def test_the_first_window_says_the_voice_key_exists(saved_settings):
    said = saved_settings
    assert keys.DEFAULT.press() in _notice(said)
    # Said once: voice input is never switched on, so nothing else would
    # mention the key, and nothing else should repeat it either.
    assert _notice(said) == ""


def test_a_welcome_worded_again_keeps_the_line(saved_settings):
    # A held welcome is worded again when the confirmed model arrives.
    said = saved_settings
    frame = _window(said)
    first = frame.notice()
    assert frame.notice() == first != ""
    assert settings.VOICE_INPUT_TOLD not in said
    frame.speak()
    assert said[settings.VOICE_INPUT_TOLD] is True
    assert frame.notice() == ""


def test_setup_that_named_the_key_leaves_the_line_out(saved_settings):
    """First-run setup's Optional features names the key when it is chosen
    there, and records it as told."""
    said = saved_settings
    said[settings.VOICE_INPUT_TOLD] = True
    assert _notice(said) == ""


def test_nothing_is_said_when_voice_input_is_off(saved_settings):
    said = saved_settings
    assert _notice(said, voice_input=False) == ""
    assert settings.VOICE_INPUT_TOLD not in said


def test_the_hidden_launcher_does_not_spend_the_one_telling(saved_settings):
    said = saved_settings
    assert _notice(said, launcher=True) == ""
    assert _notice(said) != ""


def test_the_assistants_own_welcome_names_the_key_itself(saved_settings):
    said = saved_settings
    assert _notice(said, assistant_window=True,
                   assistant=True) == ""
    assert _notice(said) != ""


def test_a_taken_voice_key_is_tried_again_before_it_is_announced(
        listener, monkeypatch):
    # A Claudio that is quitting or restarting holds the key for a few
    # seconds, and "already used by another program" then names Claudio.
    clock = [100.0]
    later = []
    failed = []
    monkeypatch.setattr(voice_listener.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(voice_listener.wx, "CallLater",
                        lambda ms, work: later.append(work) or
                        type("Later", (), {"Stop": lambda self: None})())
    monkeypatch.setattr(listener, "_failed", failed.append)
    listener._key_taken("config", "taken")
    assert len(later) == 1 and failed == []
    clock[0] += voice_listener.KEY_TAKEN_RETRY_S
    listener._key_taken("config", "taken")
    assert failed == ["taken"]
