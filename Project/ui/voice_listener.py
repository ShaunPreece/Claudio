"""The listener: one microphone, one speech model and one global key, shared by
every Claudio window on this PC. It lives in the background Claudio because
the model is loaded once and weighs 140 megabytes or more; a listener per window
would mean a copy of it per open project.

ONE "WHO THE USER IS TALKING TO" (`_talking_to`), shared by the voice key
and the listen lock. A project the voice key is used on becomes it, and so
does a project or the assistant named with "talk to". From another app the
voice key goes there, never to the assistant by default: words meant for a
project and sent to the assistant are the common mistake. A sentence that
starts "Hey Claudio," goes to the assistant on its own, leaving `_talking_to`
alone. The full order is `_front_destination`'s.

WHERE THE WORDS GO IS DECIDED WHEN THE MICROPHONE OPENS, from the window in
front at that moment. Focus moves while somebody is still talking, so a
destination worked out at the end of a sentence is the wrong one.

A Claudio window in front takes them as if typed, so its reply comes through
its UIA notifications and the screen reader, which can stop, skip and repeat
it. A project spoken to from another app reads its reply through the screen
reader from there (`ui.listen_lock`). The assistant answers aloud in its own
voice. With nothing to talk to the key says so, rather than recording into
silence.

THE LISTEN LOCK MOVES ONLY WHEN TOLD ("talk to Hydra"), never with the window
in front. It is used away from the PC, where a notification taking the front
must not send the next sentence somewhere else.

THE ASSISTANT IS ONE DESTINATION, NOT THE HUB. It is off by default and may
never be built, so nothing here may reach through it: the microphone, the
destination and the spoken status lines all belong here. Its window still
owns the spoken CONVERSATION (`ui.voice_turns`), which is its own business.
"""

import enum
import os
import queue
import threading
import time
import traceback
from dataclasses import dataclass

import wx

import background
import foreground
import mic_mute
import peers
import settings
import sound_devices
import sounds
from applog import log
from spoken import spoken_list
from stay_awake import StayAwake
from voice import channels, keys, screen_reader
from voice.screen_reader import ScreenReader


# Where a recording is going, settled as the microphone opens: a `Window` in
# front, a project `Behind` another app, `ASSISTANT`, or None for nowhere.
@dataclass(frozen=True)
class Window:
    """A Claudio window, in this process or another."""
    pid: int
    hwnd: int


@dataclass(frozen=True)
class Behind:
    """The project being talked to, spoken to from another app."""
    window: Window


class Assistant(enum.Enum):
    ASSISTANT = "assistant"


ASSISTANT = Assistant.ASSISTANT

# One cue for a project and one for the assistant. Which one plays is the
# only warning of where the words are going; saying it in words at that
# moment would slow down the thing voice exists to speed up.
CUES = {Window: "voice_start", Behind: "voice_start",
        Assistant: "voice_start_assistant"}

# Why spoken words went nowhere, with the Voice Assistant off to answer them.
DIALOG_IN_FRONT = ("A dialog is in front, so what you said was not sent. "
                   "Close it, then try again.")
WINDOW_GONE = "That window has gone, so there was nowhere to send what you said."
PROJECT_GONE = "That project has closed, so what you said was not sent."
NOT_ANSWERED = "The Claudio window did not answer, so that was not sent."
# "Hey Claudio" on its own is answered with this, and the next sentence said
# within ANSWER_CALL_WITHIN_S goes to the assistant: long enough to press the
# voice key again and start talking.
CALLED_REPLY = "Yes?"
ANSWER_CALL_WITHIN_S = 10
_CALLED = object()
# The voice key pressed with nothing to talk to.
NOTHING_TO_TALK_TO = ("No Claudio project is open to talk to. Open one, or "
                      "turn on the Voice Assistant.")

# The listen lock's tick as it hears speech start, one per destination, for
# the same reason as `CUES`.
LOCK_CUES = {Window: "voice_lock_hearing",
             Assistant: "voice_lock_hearing_assistant"}

# Each lock's explanation, shown over the window the key was pressed in.
LOCK_NOTICE_TITLE = "Listen lock"
LOCK_NOTICE = (
    "The microphone stays off until you press the Start listening button "
    "in this dialog.\n\n"
    "Before using listen lock, connect your headphones or headset.\n\n"
    "This feature locks your mic open so it's always listening, allowing "
    "you to speak to Claudio without having to press a key every time you "
    "want to speak.\n\n"
    "If you use it through speakers, Claude will hear its own replies and "
    "can keep answering itself until you turn the mic off.\n\n"
    "You can choose which open Claudio project you want to talk to by "
    "saying 'Talk to' followed by the project's name. To ask the assistant "
    "one thing, start with 'Hey Claudio', as in 'Hey Claudio, what time is it?', or "
    "say 'Talk to assistant' to keep talking to it. Say 'Mute' "
    "to stop it acting on what you say, and 'Unmute' to carry on. Say 'Stop "
    "listening' to turn listen lock off.")
LOCK_NOTICE_AGAIN = "&Show this each time the listen lock starts"
# The same for the Voice Assistant, said aloud.
LOCK_SPOKEN = (
    "The listen lock is for headphones or a headset. Through speakers, "
    "Claude hears itself and can keep answering itself. Listening until you "
    "say stop listening, or {press}. Say talk to, and a project or the "
    "assistant, to change who you are talking to, or start with Hey Claudio to "
    "ask the assistant one thing. Say mute, and unmute, to pause and carry "
    "on.")

# Said once the microphone is open when the lock's notice is switched off,
# when the start cue would otherwise be the only sign the lock is on.
LOCK_ON_SPOKEN = "Listen lock on, talking to {name}."
LOCK_MOVED = "Now listening through {name}."
# Opening the microphone of a Bluetooth headset switches it from its music
# profile to its headset profile, and its output drops out while that
# happens, taking the start cue with it. The line waits this long after the
# microphone opens so it is not lost the same way: only for a microphone the
# system says is not Bluetooth does it come at once (`headset_wait`). On
# AirPods Pro, 1 s loses the line's first words.
LOCK_ON_SPOKEN_DELAY_S = 2.0


def headset_wait():
    """How long a lock line waits after the microphone opens."""
    try:
        bluetooth = sound_devices.input_is_bluetooth()
    except Exception as exc:  # noqa: BLE001 - unknown is treated as Bluetooth
        log(f"voice: microphone connection not read: {exc!r}", name="voice")
        bluetooth = None
    return 0.0 if bluetooth is False else LOCK_ON_SPOKEN_DELAY_S


# How long a voice key held by another program is tried again before that is
# said, and how often. Picked: a quitting Claudio waits for its Claude Code to
# stop before it lets go of the key, which takes a few seconds.
KEY_TAKEN_RETRY_S = 10.0
KEY_TAKEN_POLL_MS = 1000
# How often the listen lock checks that the window it talks to is still open.
LOCK_WATCH_S = 1.0
# How long the listen lock goes with nobody talking before its tick.
LOCK_TICK_S = 20.0

NOWHERE = ("That was not sent: you are not talking to anything. Say talk to, "
           "and a project or the assistant.")

# How long the offer of the first download stands. The answer is the next
# press of the voice key, so it has to still be heard as an answer to what
# was just said; after this the offer is made again instead.
OFFER_S = 30


class VoiceListener:
    def __init__(self, host):
        """`host` is the BackgroundHost, which owns the windows this routes
        to and decides whether the assistant exists at all."""
        self.host = host
        # Also the assistant window's voice, when there is one: a second
        # speaker would talk over the first.
        self.speaker = None
        self._service = None
        self._config = None
        # Where the recording in flight is going. See `_destination`.
        self._going_to = None
        # When the first download was offered, by the monotonic clock, and
        # whether it was then asked for. See `_model_wanted`.
        self._offered_at = None
        self._waiting_for_model = False
        # The assistant switch, as of the last `apply`. See `_assistant`.
        self._assistant_on = False
        self._awake = StayAwake("Claudio is listening (the listen lock is on)")
        self._reader = ScreenReader()
        # Who the user is talking to (see the module's docstring), and the
        # project's name once it is known. A `Window`, ASSISTANT or None.
        self._talking_to = None
        self._talking_name = None
        # The project windows running a Self Drive, the latest started last
        # (`drive_changed`), and the lock guarding it: told on the peers
        # thread, read on the trigger thread.
        self._driving = []
        self._driving_lock = threading.Lock()
        # When "Hey Claudio" was last said on its own (`_for_claudio`).
        self._called_at = None
        # The listen lock is on, talking to `_talking_to`.
        self._locked = False
        # Said "mute": the lock stays on but acts only on "unmute" and "stop
        # listening". Ends with the lock.
        self._lock_muted = False
        # The headset's own mute, followed while the lock is on (`mic_mute`).
        self._headset_mute = None
        # The open projects as last asked, for Whisper to listen for.
        self._project_names = []
        # The window the user is talking to while they talk, by key or lock,
        # so the end of that speech is told to the same window. See
        # `_speech_starts`.
        self._hearing = None
        # Everything the lock sends to windows or says late, run in order on
        # one thread. See `_post`.
        self._outbox = queue.Queue()
        self._outbox_thread = None
        self._outbox_lock = threading.Lock()
        # Set as the lock ends, for `_watch_lock`.
        self._lock_over = threading.Event()
        # When the lock last heard the user or spoke, by the monotonic clock.
        self._lock_still_at = 0.0
        # When the voice key was first found taken, while it is tried again
        # (`_key_taken`), and the retry waiting to run.
        self._taken_since = None
        self._retry = None

    # ---- starting and stopping -------------------------------------------

    def apply(self, wanted, assistant):
        """Bring the listener into line with the switches. `assistant` is
        whether the assistant may answer, which decides both the fallback
        destination and whether the natural voice is downloaded."""
        self._assistant_on = bool(assistant)
        if not wanted:
            self.stop()
            return
        config = self._config_now(assistant)
        if config == self._config and self._service is not None:
            return
        # A changed model, voice, key or microphone timing rebuilds the
        # listener; the assistant's conversation stays.
        self.stop()
        self._taken_since = None
        self._start(config)

    def stop(self):
        if self._retry is not None:
            self._retry.Stop()
            self._retry = None
        if self._service is not None:
            self._service.stop()
            self._service = None
        if self.speaker is not None:
            self.speaker.close()
            self.speaker = None
        self._config = None

    @staticmethod
    def _config_now(assistant):
        saved = settings.read_all()
        return (settings.VOICE_MODEL.get(saved),
                settings.ASSISTANT_VOICE.get(saved),
                settings.ASSISTANT_RATE.get(saved), keys.saved(all_saved=saved),
                settings.MIC_WAIT_FOR_SPEECH.get(saved),
                settings.MIC_QUIET_AFTER.get(saved),
                bool(assistant), keys.saved(keys.LOCK, saved),
                settings.LOCK_QUIET_AFTER.get(saved),
                settings.LOCK_IDLE.get(saved))

    def _start(self, config):
        from voice.service import VoiceService
        from voice.speaker import Speaker
        from voice.taps import KeyTaken
        from voice.trigger import TriggerError

        (model, name, rate, key, wait_for_speech, quiet_after, assistant,
         lock_key, lock_quiet_after, lock_idle) = config
        if keys.clash(key, lock_key):
            # Settings refuse this; a hand-edited file could still hold it.
            log(keys.clash(key, lock_key), name="voice")
            lock_key = None
        self._config = config
        # The natural voice speaks the assistant's answers and nothing else,
        # so dictating into project windows never fetches it. The screen
        # reader is silenced as it starts, or a window's reply talks over it.
        self.speaker = Speaker(name, rate, allow_natural=assistant,
                               before_speaking=self._reader.silence)
        if assistant and self.host.build_assistant() is None:
            self.stop()
            return
        self._service = VoiceService(
            model,
            on_listening=self._listening,
            on_closed=self._speech_ends,
            on_heard=lambda text: wx.CallAfter(self._heard, text),
            on_nothing=lambda _reason: wx.CallAfter(self._idle),
            on_error=lambda message: wx.CallAfter(self._failed, message),
            on_status=self.say,
            on_ready=lambda: wx.CallAfter(self._ready),
            voice_key=key,
            wait_for_speech_s=wait_for_speech,
            quiet_after_s=quiet_after,
            lock_key=lock_key,
            lock_handler=self,
            lock_quiet_after_s=lock_quiet_after,
            lock_idle_s=lock_idle * 60,
        )
        try:
            self._service.start()
        except KeyTaken as exc:
            self._service = None
            self._key_taken(config, str(exc))
        except TriggerError as exc:
            self._service = None
            self._failed(str(exc))
        else:
            self._taken_since = None

    def _key_taken(self, config, message):
        """The voice key is held by another program. Tried again for
        `KEY_TAKEN_RETRY_S` before saying so: a Claudio that is exiting, or
        restarting, lets go of it only once it has finished."""
        now = time.monotonic()
        if self._taken_since is None:
            self._taken_since = now
        if now - self._taken_since >= KEY_TAKEN_RETRY_S:
            self._taken_since = None
            self._failed(message)
            return
        log("voice key taken, trying again", name="voice")

        def again():
            self._retry = None
            self.stop()
            self._start(config)

        self._retry = wx.CallLater(KEY_TAKEN_POLL_MS, again)

    def say(self, text):
        if self.speaker is not None:
            self.speaker.say(text)

    def _assistant(self):
        """The Assistant's window while the Voice Assistant is switched on,
        else None. Switched off with the window on screen, it takes spoken
        words only by being in front, like any other Claudio window."""
        return self.host.assistant if self._assistant_on else None

    # ---- the microphone ---------------------------------------------------

    def _listening(self):
        """On the trigger thread, as the microphone opens. The cue to play,
        or None to refuse."""
        speaker = self.speaker
        if speaker is None:
            return None     # stopping, between the service and the speaker
        # Before anything else: pressing the key stops Claude talking,
        # whether or not this press ends up recording. Anything said over
        # the user is recorded with them.
        speaker.silence()
        going_to = self._destination()
        if going_to is None:
            sounds.play_full("voice_none")
            self.say(NOTHING_TO_TALK_TO)
            return None
        if not self._model_wanted():
            return None
        self._going_to = going_to
        self._speech_starts(going_to.window if isinstance(going_to, Behind)
                            else going_to)
        speaker.prepare()
        return CUES[type(going_to)]

    def _speech_starts(self, going_to):
        """The user has started talking, by voice key or listen lock, to
        `going_to`. Everything that could talk over them stops: this
        listener's voice and the screen reader here, and a window's own
        voice there, which also holds back a reply arriving until
        `_speech_ends` rather than reading it over them. A spoken question
        waits rather than timing out mid-answer. Any thread."""
        speaker = self.speaker
        if speaker is not None:
            speaker.silence()
            speaker.hold()
        if isinstance(going_to, Window):
            self._reader.silence()
            self._hearing = going_to
            self._tell(going_to, peers.LOCK_HEARING)
        assistant = self._assistant()
        if assistant is not None:
            assistant.voice.approvals.mic_opened()
            wx.CallAfter(assistant.voice.listening)

    def _speech_ends(self):
        """The speech `_speech_starts` was told of has ended: let go of all
        it held. Also the service's `on_closed`. Any thread."""
        if self.speaker is not None:
            self.speaker.release()
        self._tell(self._hearing, peers.LOCK_QUIET)
        self._hearing = None
        assistant = self._assistant()
        if assistant is not None:
            assistant.voice.approvals.mic_closed()

    def _model_wanted(self):
        """Whether to record, given that the speech recognition model may not
        be here yet. Nothing is downloaded on a first press of the key: the
        offer is spoken, and the next press is the answer to it.

        A spoken question rather than a dialog. This process is never in the
        foreground, so a window it opened would appear behind whatever the
        user is working in, with the keyboard still there."""
        if self._service.model_ready:
            if not self._waiting_for_model:
                return True
            self.say("The speech recognition model is still downloading.")
            return False
        now = time.monotonic()
        answered = (self._offered_at is not None
                    and now - self._offered_at <= OFFER_S)
        self._offered_at = None if answered else now
        if not answered:

            press = keys.saved().press()
            size = background.voice_input_download_mb(self._service.model)
            sounds.play_full("voice_none")
            self.say(
                f"Speaking to Claudio needs a {size} megabyte download "
                f"the first time. {press} again to start it.")
            return False
        self._waiting_for_model = True
        self._service.fetch_model()
        return False

    def _destination(self):
        """Where the words about to be spoken will go. On the trigger
        thread."""
        assistant = self._assistant()
        if assistant is not None and assistant.voice.approvals.pending:
            # A question the assistant asked aloud takes its answer wherever
            # the user happens to be.
            return ASSISTANT
        return self._front_destination()

    def _front_destination(self):
        """Where the words go, first match:
          1. A project window running a Self Drive, whatever is in front: the
             user is in the app it drives, and "stop" must reach the drive.
          2. The Claudio window in front.
          3. The assistant, once "talk to the assistant" has been said.
          4. The project last spoken to.
          5. The open project window most recently in front.
          6. The assistant, only when no project is open.
        None when there is nothing at all."""
        voice_input = settings.VOICE_INPUT.get()
        front = _claudio_window_in_front() if voice_input else None
        if voice_input:
            driving = self._driving_window()
            if driving is not None:
                return driving if front == driving else Behind(driving)
        if front is not None:
            return front
        talking_to = self._talking_to
        if talking_to is ASSISTANT:
            if self._assistant() is not None:
                return ASSISTANT
        elif (voice_input and talking_to is not None
              and foreground.window_exists(talking_to.hwnd)):
            return Behind(talking_to)
        if voice_input:
            nearest = self._nearest_project()
            if nearest is not None:
                return Behind(nearest)
        return ASSISTANT if self._assistant() is not None else None

    def drive_changed(self, pid, hwnd, on):
        """A Self Drive has started (`on`) or ended in the window `hwnd` of
        process `pid` (`peers.tell_drive`). On the peers thread."""
        window = Window(pid, hwnd)
        with self._driving_lock:
            if window in self._driving:
                self._driving.remove(window)
            if on:
                self._driving.append(window)
        log(f"drive {'started' if on else 'ended'} in window {hwnd} in "
            f"{pid}", name="voice")
        return True

    def _driving_window(self):
        """The window running the latest drive to start, or None. A window
        that closed mid-drive never says the drive ended, so one no longer
        open is forgotten here."""
        with self._driving_lock:
            self._driving = [window for window in self._driving
                             if foreground.window_exists(window.hwnd)]
            return self._driving[-1] if self._driving else None

    def _nearest_project(self):
        """The open project window nearest the front, from the windows'
        order on screen, or None. Asks every Claudio for its windows, so it
        is reached only with no project to go to otherwise."""
        windows = [window for window, _name in self._project_windows()]
        nearest = foreground.nearest_front([window.hwnd for window in windows])
        return next((window for window in windows if window.hwnd == nearest),
                    None)

    # ---- where the words go ------------------------------------------------

    def _heard(self, text):
        from voice import commands

        going_to, self._going_to = self._going_to, None
        if going_to is None:
            return
        request = self._for_claudio(text)
        if request is _CALLED:
            self._answer_call()
            return
        if request is not None:
            self._to_assistant(request)
            return
        switch = commands.switch(text)
        if switch is not None:
            self._idle()
            self._post(self._switch, *switch, text, going_to, False)
            return
        self._deliver(going_to, text)

    def _for_claudio(self, text):
        """What `text` asks the assistant alone, or None: what follows "Hey
        Claudio," at its start, or the whole of it said straight after "Hey
        Claudio" on its own (`ANSWER_CALL_WITHIN_S`). `_CALLED` for "Hey
        Claudio" on its own. Only while the Voice Assistant is on: with it
        off, the whole of `text` goes where it was going."""
        from voice import commands

        if self._assistant() is None:
            return None
        called_at, self._called_at = self._called_at, None
        request = commands.claudio_request(text)
        if request is not None:
            return request
        if commands.name_alone(text):
            self._called_at = time.monotonic()
            return _CALLED
        if (called_at is not None
                and time.monotonic() - called_at < ANSWER_CALL_WITHIN_S
                and commands.switch(text) is None):
            return text
        return None

    def _answer_call(self):
        """"Hey Claudio" on its own: say so, and the next sentence goes to
        the assistant."""
        self._idle()
        self.say(CALLED_REPLY)

    def _deliver(self, going_to, text, locked=False):
        """Hand `text` to where it is going. `locked`: the listen lock heard
        it, which each destination treats differently (`take_spoken`)."""
        if going_to is ASSISTANT:
            self._to_assistant(text, locked=locked)
            return
        if locked:
            # In order with the lock's news for windows (`_post`).
            self._post(self._offer, going_to, text, peers.SPOKEN_LOCK)
            return
        if isinstance(going_to, Behind):
            # In order after the LOCK_HEARING and LOCK_QUIET it was told.
            self._post(self._offer, going_to.window, text, peers.SPOKEN_AWAY)
            return
        if going_to.pid == os.getpid():
            # The assistant's or the launcher's own window, shown and in front.
            if self.host.take_spoken(going_to.hwnd, text):
                self._idle()
            else:
                # Turned down by a window that still exists is a dialog of
                # this process's own in front; otherwise it closed while the
                # words were spoken.
                self._to_assistant(text, unsent=DIALOG_IN_FRONT
                                   if foreground.window_exists(going_to.hwnd)
                                   else WINDOW_GONE)
            return
        threading.Thread(target=self._offer,
                         args=(going_to, text, peers.SPOKEN_FRONT),
                         name="voice-route", daemon=True).start()

    def _offer(self, window, text, how):
        """Off the GUI thread: a window that does not answer holds the pipe
        for seconds. `how`: peers `SPOKEN_*`."""
        pid, hwnd = window.pid, window.hwnd
        if pid == os.getpid():
            taken = self.host.take_spoken(hwnd, text, how)
        else:
            taken = peers.send_prompt(pid, hwnd, text, how)
        outcome = ({True: "taken", False: "not taken", None: "no answer"}
                   [taken] if taken in (True, False, None)
                   else f"taken for window {taken}")
        log(f"spoken prompt for window {hwnd} in {pid} ({how}): {outcome}",
            name="voice")
        wx.CallAfter(self._offered, taken, text, how, window)

    def _offered(self, taken, text, how=peers.SPOKEN_FRONT, window=None):
        if how == peers.SPOKEN_LOCK and not taken:
            # A lock's prompt is taken whatever is in front of its window, so
            # not taken means the window, or its whole process, has gone.
            self._idle()
            self._lock_window_gone()
            return
        if how == peers.SPOKEN_AWAY and taken is False:
            # Taken whatever is in front of it, so the window has gone. Not
            # handed to the assistant, which could act on words meant for a
            # project in its own folder.
            self._idle()
            self.say(PROJECT_GONE)
            return
        if how == peers.SPOKEN_AWAY and taken:
            # Already the project talked to, unless it was chosen as the one
            # driving or the one nearest the front: it is from now on.
            self._idle()
            self._talk_to(window)
            return
        if taken is False:
            # In front is one of a window's dialogs, so the words were not
            # meant for a conversation.
            self._to_assistant(text, unsent=DIALOG_IN_FRONT)
            return
        self._idle()
        if taken is None:
            # Not handed to the assistant instead: words meant for a project
            # could do something there that was never asked for.
            self.say(NOT_ANSWERED)
        elif how == peers.SPOKEN_FRONT and window.pid != os.getpid():
            # Taken by the project's own window, not one of its dialogs, or
            # for it by one it owns (a Self Drive dialog), which names the
            # project's window: the dialog is about to close.
            self._talk_to(window if taken is True
                          else Window(window.pid, taken))

    def _to_assistant(self, text, unsent=WINDOW_GONE, locked=False):
        """The assistant answers. With the Voice Assistant off there is none,
        and `unsent` says why the words went nowhere: a window turning them
        down, or the assistant chosen as the destination and gone since the
        microphone opened."""
        assistant = self._assistant()
        if assistant is None:
            sounds.play_full("voice_none")
            self.say(unsent)
            return
        assistant.voice.heard(text, locked=locked)

    def _idle(self):
        """Nothing more for the assistant to do with this recording: it was
        sent elsewhere, or there was nothing to send."""
        assistant = self._assistant()
        if assistant is not None:
            assistant.voice.nothing()

    # ---- the listen lock (see `voice.lock`) ----------------------------------

    def lock_starting(self):
        """On the trigger thread. The cue to play, or None to refuse."""
        speaker = self.speaker
        if speaker is None:
            return None
        speaker.silence()
        going_to = self._front_destination()
        if going_to is None:
            sounds.play_full("voice_none")
            self.say(NOTHING_TO_TALK_TO)
            return None
        if not self._model_wanted():
            return None
        if isinstance(going_to, Behind):
            going_to = going_to.window
        # Before `_locked`, so a window the voice key left is told so.
        self._talk_to(going_to)
        self._locked = True
        self._tell(going_to, peers.LOCK_ON)
        self._awake.hold()
        self._headset_mute = mic_mute.follow(
            lambda muted: wx.CallAfter(self._set_muted, muted, "headset"))
        self._lock_over = threading.Event()
        self._lock_still_at = time.monotonic()
        threading.Thread(target=self._watch_lock, args=(self._lock_over,),
                         name="voice-lock-watch", daemon=True).start()
        return "voice_lock_on"

    def _watch_lock(self, over):
        """Once a second while the lock is on. Ends it once the window it
        talks to has closed, however it closed: noticed here rather than at
        the next prompt not taken, which could be minutes away with the
        microphone open and the PC kept awake for nothing. And after
        `LOCK_TICK_S` with nobody talking, ticks, so an open microphone is
        never forgotten."""
        from voice import lock

        while not over.wait(LOCK_WATCH_S):
            going_to = self._talking_to
            if (isinstance(going_to, Window)
                    and not foreground.window_exists(going_to.hwnd)):
                service = self._service
                if service is not None:
                    service.end_lock(lock.CLOSED)
                return
            now = time.monotonic()
            speaker = self.speaker
            if self._hearing is not None or (speaker is not None
                                             and speaker.speaking):
                self._lock_still_at = now
            elif now - self._lock_still_at >= LOCK_TICK_S:
                sounds.play_full("voice_lock_listening")
                self._lock_still_at = now

    def lock_ready(self):
        """On the lock's thread, before the microphone opens: finds the name
        of what the lock is talking to and the open projects. Unless switched
        off (`settings.LOCK_EXPLAIN`), the lock then explains itself, and
        the microphone waits for the end of it: open, it would hear the user
        start talking and silence the warning about headphones before a word
        of it was said."""
        asked_at = time.monotonic()
        windows = self._project_windows()
        log(f"listen lock: {len(windows)} project windows found in "
            f"{time.monotonic() - asked_at:.2f}s", name="voice")
        lock_to = self._talking_to
        if isinstance(lock_to, Window):
            self._talking_name = _name_of(lock_to, windows)
        if not settings.LOCK_EXPLAIN.get():
            return True
        if not self._locked:
            # Ended while the windows were asked for, which can take seconds:
            # a notice now would offer to start a lock that is already over.
            log("listen lock: ended before its notice, so none is shown",
                name="voice")
            return False
        if isinstance(lock_to, Window):
            log(f"listen lock: asking window {lock_to.hwnd} in "
                f"{lock_to.pid} to show its notice", name="voice")
            asked_at = time.monotonic()
            answer = self._lock_notice(lock_to)
            log(f"listen lock: notice {_notice_outcome(answer)}, after "
                f"{time.monotonic() - asked_at:.1f}s", name="voice")
            if answer is not None:
                started, again = answer
                # Honoured after Cancel too: the box was unticked on purpose.
                if not again:
                    settings.LOCK_EXPLAIN.save(False)
                return started
        # The Voice Assistant, or a window that could not show it: said
        # aloud, with the microphone shut until the end of it.
        self._say_to(LOCK_SPOKEN.format(press=keys.saved().press()),
                     lock_to, wait=True)
        return True

    def lock_listening(self):
        """On the lock's thread, once the microphone is open. Without the
        notice, the start cue is the only sign the lock came on, so the lock
        says so in words as well."""
        if settings.LOCK_EXPLAIN.get():
            return
        # A timer, so the lock's thread goes straight on to listening.
        line = LOCK_ON_SPOKEN.format(name=self._label())
        timer = threading.Timer(headset_wait(), self._lock_on_said,
                                args=(line, self._talking_to))
        timer.daemon = True
        timer.start()

    def _lock_on_said(self, line, going_to):
        # Not over the user, who may have started talking in the meantime.
        if self._hearing is None and self._talking_to == going_to:
            self._say_to(line, going_to)

    def lock_moved(self, name):
        """The system's default microphone changed under the lock, which
        has moved to it: said, as otherwise the lock goes on hearing through
        a device the user did not choose, or stops when one is put away.
        After the same wait as `LOCK_ON_SPOKEN`, since a Bluetooth headset's
        output drops out as the move opens its microphone."""
        timer = threading.Timer(
            headset_wait(), self._post,
            args=(self._say_to, LOCK_MOVED.format(name=name),
                  self._talking_to))
        timer.daemon = True
        timer.start()

    def _lock_notice(self, target):
        """The lock's explanation in a dialog over the window the lock key
        was pressed in, where it can be read again before anything is heard.
        (started, show it again) as `MainFrame.show_notice` gives them, or
        None if it could not be shown."""
        if target.pid == os.getpid():
            return self.host.show_notice(target.hwnd, LOCK_NOTICE_TITLE,
                                         LOCK_NOTICE, LOCK_NOTICE_AGAIN)
        return peers.show_notice(target.pid, target.hwnd, LOCK_NOTICE_TITLE,
                                 LOCK_NOTICE, LOCK_NOTICE_AGAIN)

    def lock_hotwords(self):
        return ", ".join(self._project_names)

    def _project_windows(self):
        """[(Window, project name)] for every project window open now,
        asking each Claudio in turn. Off the GUI thread: a window that does
        not answer holds its pipe for seconds."""
        windows = []
        for pid in peers.find():
            for window in peers.windows(pid) or ():
                windows.append((Window(pid, window["hwnd"]), window["name"]))
        self._project_names = sorted({name for _window, name in windows})
        return windows

    def _window_says(self, window, text, wait):
        """Where the reader cannot be handed a line from the background
        (VoiceOver), the window gives it as its own. True if it did; `wait`
        then waits as long as the line should take to read."""
        if window.pid == os.getpid():
            said = self.host.say_line(window.hwnd, text)
        else:
            said = peers.say_line(window.pid, window.hwnd, text)
        log(f"lock line for window {window.hwnd} in {window.pid}: "
            f"{_line_outcome(said)}", name="voice")
        if said and wait:
            time.sleep(screen_reader.reading_time(text))
        return bool(said)

    def _say_to(self, text, going_to, wait=False):
        """A line of the listener's own for whoever is talked to. To a
        window, through the screen reader, which reads that window's replies;
        otherwise, or with no reader to take it, in the listener's voice.
        `wait`: return once it has been said. True if it was, as far as can
        be told. Blocks for as long as the screen reader takes to answer, so
        never on the GUI thread."""
        if isinstance(going_to, Window):
            if channels.READER_TAKES_LINES:
                if self._reader.say(text, wait):
                    return True
            elif self._window_says(going_to, text, wait):
                return True
        speaker = self.speaker
        if speaker is None:
            return False
        if wait:
            return speaker.say_and_wait(text)
        speaker.say(text)
        return True

    def lock_speech(self):
        """On the microphone's thread: the user has started talking. Stop
        every voice that could be talking over them, at once, and settle
        where the words go. The lock's own destination, unless the Voice
        Assistant is waiting on an answer. Muted, nothing is stopped and
        no cue plays: the user is talking to someone else, and only
        "unmute" is listened for."""
        if self._lock_muted:
            self._hearing = None
            return self._talking_to
        assistant = self._assistant()
        if assistant is not None and assistant.voice.approvals.pending:
            going_to = ASSISTANT
        else:
            going_to = self._talking_to
        sounds.play_full("voice_none" if going_to is None
                         else LOCK_CUES[type(going_to)])
        # The lock's window, even when the words are an answer to the
        # assistant: its reply must not be read over them either.
        self._speech_starts(self._talking_to)
        return going_to

    def lock_quiet(self):
        """On the microphone's thread: the speech `lock_speech` was told of
        has ended and is about to be recognised. What it held is let go here,
        not once the words are known, by which time the user may be talking
        again."""
        self._speech_ends()
        # A window's reply, read by the screen reader, is not seen from here:
        # the user's last words are the nearest sign of one on its way.
        self._lock_still_at = time.monotonic()

    def lock_heard(self, text, going_to):
        wx.CallAfter(self._lock_heard, text, going_to)

    def lock_muted(self):
        """Whether the lock is muted, for the microphone's thread: no cue
        then for words heard."""
        return self._lock_muted

    def lock_nothing(self, _reason):
        wx.CallAfter(self._lock_utterance_over)

    def lock_ended(self, reason, message):
        from voice import lock

        # At once, from whichever thread: keeping the PC awake must not
        # outlast the lock by a message queue's delay.
        self._locked = False
        self._awake.release()
        self._lock_over.set()
        if reason != lock.CANCELLED:
            sounds.play_full("voice_lock_off")
        wx.CallAfter(self._lock_ended, reason, message)

    def _lock_utterance_over(self):
        self._idle()

    def _lock_heard(self, text, going_to):
        from voice import commands

        if commands.wants_stop_listening(text):
            self._idle()
            if self._service is not None:
                self._service.end_lock()
            return
        if self._lock_muted:
            self._idle()
            if commands.wants_unmute(text):
                self._set_muted(False, "spoken")
            else:
                self._remind_muted()
            return
        if commands.wants_mute(text):
            self._idle()
            self._set_muted(True, "spoken")
            return
        switch = commands.switch(text)
        if switch is not None:
            self._idle()
            self._post(self._switch, *switch, text, going_to, True)
            return
        request = self._for_claudio(text)
        if request is _CALLED:
            self._answer_call()
            return
        if request is not None:
            self._to_assistant(request, locked=True)
            return
        self._lock_send(text, going_to)

    @staticmethod
    def _remind_muted():
        """A cue, never words, each time the muted lock hears anything but
        "unmute": it hears every remark in the room, and a spoken reminder
        for each talks over whatever is being listened to."""
        sounds.play_full("voice_lock_muted")

    def _set_muted(self, muted, how):
        """On the GUI thread: mute or unmute the listen lock, `how` being
        "spoken" or "headset" (`mic_mute`)."""
        if not self._locked or muted == self._lock_muted:
            return
        self._lock_muted = muted
        log(f"listen lock {'muted' if muted else 'unmuted'} ({how})",
            name="voice")
        line = ("Muted. Say unmute to carry on." if muted and how == "spoken"
                else "Muted." if muted else "Unmuted.")
        self._post(self._say_to, line, self._talking_to)

    def _lock_send(self, text, going_to):
        if going_to is None:
            self._idle()
            self.say(NOWHERE)
            return
        self._deliver(going_to, text, locked=True)

    def _switch(self, kind, spoken_name, text, going_to, locked):
        """On the outbox thread: "talk to", "which project". `text` and
        `going_to` are the utterance itself, sent as a prompt after all when
        its words also begin requests (`commands.OPEN_PROJECT`), name no open
        project and are going to a project window.

        `locked` is whether the listen lock heard it, fixed when it was
        posted: `_project_windows` can take seconds, and a lock started
        meanwhile must not turn a voice key utterance into a lock one."""
        from voice import commands, lock_targets

        windows = self._project_windows()
        if (not locked and isinstance(going_to, Window)
                and going_to.pid != os.getpid()):
            # Said with the voice key in a project's window, which is then
            # the one talked to, if it is the window and not one of its
            # dialogs.
            name = _name_of(going_to, windows)
            if name is not None:
                self._talk_to(going_to, name)
        if isinstance(self._talking_to, Window) and self._talking_name is None:
            self._talking_name = _name_of(self._talking_to, windows)
        if kind == commands.WHICH:
            if self._talking_to is None:
                self._say_to(NOWHERE, None)
            else:
                self._say_to(f"Talking to {self._label()}.", self._talking_to)
            return
        if kind == commands.ASSISTANT:
            if self._assistant() is None:
                self._say_to("The Voice Assistant is off, so you are still "
                             f"talking to {self._label()}.", self._talking_to)
                return
            self._talk_to(ASSISTANT)
            self._say_to("Talking to the assistant.", ASSISTANT)
            return
        names = [name for _window, name in windows]
        found = lock_targets.match(spoken_name, names)
        if len(found) == 1:
            window, name = next((window, name) for window, name in windows
                                if name == found[0])
            self._talk_to(window, name)
            self._say_to(f"Talking to {name}.", window)
        elif (not found and kind == commands.OPEN_PROJECT
              and isinstance(going_to, (Window, Behind))):
            # A request to a project ("switch to dark mode"). Not to the
            # assistant, which cannot switch anything and would guess at
            # an answer, leaving the user stuck there.
            if locked:
                self._offer(going_to, text, peers.SPOKEN_LOCK)
            else:
                wx.CallAfter(self._deliver, going_to, text)
        elif found:
            self._say_to(f"Which one: {spoken_list(found)}?",
                         self._talking_to)
        elif names:
            listed = spoken_list(sorted(names))
            self._say_to(f"No open project is called {spoken_name}. Open "
                         f"projects are {listed}.", self._talking_to)
        else:
            self._say_to("No projects are open.", self._talking_to)

    def _talk_to(self, going_to, name=None):
        """Make `going_to` who the user talks to. While the lock is on, a
        window is told when it starts and stops being talked to: while it
        is, it reads its replies from anywhere and asks for permissions
        aloud. Otherwise the window left is told the voice key has moved
        on, so its replies are read only with it in front again."""
        was = self._talking_to
        if going_to == was:
            if name is not None:
                self._talking_name = name
            return
        self._talking_to, self._talking_name = going_to, name
        if self._locked:
            self._tell(was, peers.LOCK_AWAY)
            self._tell(going_to, peers.LOCK_ON)
        else:
            self._tell(was, peers.VOICE_MOVED)

    def _tell(self, going_to, state):
        """Tell the window `going_to` names the lock's `state` (peers
        `LOCK_*`), without waiting: called on the microphone's thread, where
        a window slow to answer would hold up barge-in."""
        if isinstance(going_to, Window):
            self._post(self._tell_now, going_to, state)

    def _tell_now(self, window, state):
        try:
            if window.pid == os.getpid():
                self.host.lock_state(window.hwnd, state)
            else:
                peers.lock_state(window.pid, window.hwnd, state)
        except Exception as exc:
            log(f"listen lock {state} not told to window {window.hwnd}: "
                f"{exc!r}", name="voice")

    def _post(self, job, *args):
        """Run `job(*args)` on the outbox thread, after everything posted
        before it. Prompts, lock states, switches and late lines all go this
        way: each answered before the next is sent, they reach a window in
        the order they were made. On threads of their own, two prompts, or a
        switch's `LOCK_ON` and the prompt after it, could arrive the wrong
        way round. Called from several threads."""
        self._outbox.put((job, args))
        with self._outbox_lock:
            if self._outbox_thread is None:
                self._outbox_thread = threading.Thread(
                    target=self._run_outbox, name="voice-lock-outbox",
                    daemon=True)
                self._outbox_thread.start()

    def _run_outbox(self):
        while True:
            job, args = self._outbox.get()
            try:
                job(*args)
            except Exception:
                log("listen lock outbox: " + traceback.format_exc(),
                    name="voice")

    def _label(self):
        if self._talking_to is ASSISTANT:
            return "the assistant"
        return self._talking_name or "the project window"

    def _lock_window_gone(self):
        """A prompt from the lock was not taken: its window has closed before
        `_watch_lock` noticed. The words are not handed to the
        assistant instead, which could act on them in its own folder."""
        from voice import lock

        if self._service is not None:
            self._service.end_lock(lock.CLOSED)

    def _lock_ended(self, reason, message):
        from voice import lock

        going_to, name = self._talking_to, self._label()
        self._locked = False
        # Off rather than moved: it stays the project talked to.
        self._tell(going_to, peers.LOCK_OFF)
        self._lock_muted = False
        if self._headset_mute is not None:
            self._headset_mute.stop()
            self._headset_mute = None
        # Ended mid-utterance, or with utterances not yet recognised: nothing
        # else lets go of what `lock_speech` held.
        self._speech_ends()
        self._idle()
        if (reason in (lock.KEY, lock.SPOKEN, lock.IDLE, lock.LOST)
                and isinstance(going_to, Window)):
            # Focus is left alone while the lock is on, so the user can talk
            # to a project from the page they are testing. Once it ends,
            # whoever comes back to the PC finds the project they were last
            # talking to in front, not whatever was there when it started.
            threading.Thread(target=_bring_forward, args=(going_to.hwnd,),
                             name="voice-lock-forward", daemon=True).start()
        if reason == lock.IDLE:
            minutes = settings.LOCK_IDLE.get()
            self._post(self._say_to, f"Stopped listening: nothing was said "
                       f"for {minutes} minutes.", going_to)
        elif reason == lock.CLOSED:
            self._post(self._say_to, f"{name} has closed, so listening has "
                       "stopped.", going_to)
        elif message:
            self._post(self._say_to, f"{message} Listening has stopped.",
                       going_to)

    # ---- what the listener says for itself ----------------------------------

    def _ready(self):
        """The model is loaded. The welcome is said once, after the assistant
        has been switched on, rather than at every sign-in."""
        if self._waiting_for_model:
            self._waiting_for_model = False

            self.say(f"Voice is ready. {keys.saved().press()} and say what "
                     "you want.")
            return
        if not settings.VOICE_WELCOME.get():
            return
        settings.VOICE_WELCOME.save(False)

        key = keys.saved()
        self.say(f"The Voice Assistant is ready. To ask it something from "
                 f"anywhere, {key.press()} and start with Hey Claudio, "
                 f"as in Hey Claudio, what time is it. {key.again().capitalize()} "
                 "when you have finished.")

    def _failed(self, message):
        self._waiting_for_model = False
        log(f"voice unavailable: {message}", name="voice")
        self.say(message)
        self.host.notify("Claudio voice", message)


def _bring_forward(hwnd):
    """Put `hwnd` in front, if it is still open. Blocks for up to a few
    seconds."""
    if not foreground.window_exists(hwnd):
        return
    if not foreground.bring_forward(hwnd):
        log(f"listen lock ended: window {hwnd} could not be brought to the "
            "front", name="voice")


def _notice_outcome(answer):
    """How the lock's notice was answered, for the log: `answer` as
    `_lock_notice` returns it."""
    if answer is None:
        return "could not be shown"
    started, again = answer
    said = "answered Start listening" if started else "not started"
    return said if again else f"{said}, show again unticked"


def _line_outcome(said):
    if said is None:
        return "no answer"
    return "said by the window" if said else "window not in front"


def _name_of(window, windows):
    """The project name `windows` (as `_project_windows` gives them) has for
    `window`, or None if it is not one of them."""
    return next((name for each, name in windows if each == window), None)


def _claudio_window_in_front():
    """The top-level window in front if it belongs to a Claudio process,
    this one included, else None. Called on the trigger thread."""
    front = foreground.front_window()
    if front is None:
        return None
    hwnd, pid, _title = front
    if pid != os.getpid() and pid not in peers.find():
        return None
    return Window(pid, hwnd)
