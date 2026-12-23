"""The assistant's voice: sentences spoken one after another, in order,
silenced at once when the user starts talking, and held while the microphone
is open. Anything said over the user is recorded with them: the recogniser
hears it as part of their words.

A natural voice (`voice.kokoro`) by default, a system voice if one is
chosen, or the user's own screen reader (`kokoro.SCREEN_READER`), the
lightest: nothing to download or load. The system voice is also the
fallback: it speaks while the natural voice is not on disk, for good if that
voice cannot load, and whenever no screen reader can take a line. The
transcript's own speech is no use here: a window raises it only while it is
active, and the assistant's window is hidden.

THE SPEAKER NEVER DOWNLOADS. The natural voice is fetched in a window
(`ui.voice_setup`), which can be cancelled and reports a failure where it can
be read again. A speaker that fetched it too turned a Cancel into a 350
megabyte download at the next sign-in, spoken over the screen reader.

WITHOUT THE ASSISTANT THERE IS STILL A SPEAKER, system voice only. Voice
input still has to say when a download is starting or when the microphone
has nowhere to send what it heard, and those lines are not worth 350
megabytes of natural voice.

The channels are used from a thread of their own, readied by
`channels.speech_thread`: Windows' voice must be used only from the thread
that created it.
"""

import queue
import threading
import time
import traceback

from applog import log
from system_names import ASSISTANT_READERS, COMPUTER, SYSTEM_VOICE

from . import channels, kokoro
from .screen_reader import ReaderChannel
from .sentences import split


_NOT_DOWNLOADED = (
    f"Claude's natural voice is not on this {COMPUTER}, so the {{voice}} is "
    "used. To download it, open App settings, and on the Voice Assistant "
    "tab, choose Download missing voice files. Or choose another voice "
    "there.")
_NO_READER = (
    "No screen reader that Claudio can speak through is running, so Claude "
    "answers in the {voice}. "
    f"{ASSISTANT_READERS} can take Claude's answers.")


class Speaker:
    def __init__(self, voice=None, rate=None, allow_natural=True,
                 before_speaking=None):
        """`voice`: the assistant's voice setting, see
        `kokoro.voice_from_setting`, or `kokoro.SCREEN_READER`.
        `allow_natural`: False keeps to the system voice.
        `before_speaking()`: called on
        the speaker's thread as it starts talking after a silence, not before
        every sentence: under Narrator, silencing the screen reader is a Ctrl
        keystroke into the app in front. Never called when speaking through
        the screen reader, whose own interrupt does that instead."""
        self._through_reader = voice == kokoro.SCREEN_READER
        self._before_speaking = (None if self._through_reader
                                 else before_speaking)
        # The same silence, kept to stop a reader that has queued what it
        # was handed (`ReaderChannel`).
        self._stop_reader = before_speaking if self._through_reader else None
        natural = kokoro.voice_from_setting(voice)
        self._system_voice = (None if natural or voice in (
            kokoro.WINDOWS_DEFAULT, kokoro.SCREEN_READER) else voice)
        self._rate = rate
        # Built at once, used only once its files are on disk.
        self._natural = (kokoro.KokoroChannel(natural, rate or 0)
                         if natural and allow_natural else None)
        self._natural_ready = False
        # On disk but would not load: never tried again by this speaker.
        self._natural_failed = False
        self._notice = None
        self._queue = queue.Queue()
        # Bumped by silence(). A sentence carries the generation it was queued
        # in, so everything queued before a silence is dropped unspoken, and
        # the one being spoken is cut short by its poll.
        self._generation = 0
        # How many lines the screen reader has cut off. Written on the
        # speaker's thread only.
        self.cuts = 0
        # Clear while the microphone is open. See `hold`.
        self._open = threading.Event()
        self._open.set()
        self._talking = False
        self._channel = None
        self._thread = threading.Thread(target=self._run, name="voice-speaker",
                                        daemon=True)
        if self._natural is not None:
            # Decided before the thread starts, so the first sentence knows.
            self._natural_ready = kokoro.is_downloaded()
            # Said once, ahead of the first thing this speaker is asked to
            # say: queued now, it would be spoken at sign-in, unasked.
            if not self._natural_ready:
                self._notice = _NOT_DOWNLOADED.format(voice=SYSTEM_VOICE)
        self._thread.start()

    def say(self, text, volume=1.0):
        """Queue `text` a sentence at a time. The natural voice makes a whole
        item before playing any of it, so a paragraph queued as one starts
        seconds late: 4.8 s for the first approval question, by which time
        the user may have pressed the voice key and silenced it. `volume`:
        a share of the normal level, honoured by the natural voice and the
        Mac's system voice; Windows' voice speaks at its own."""
        generation = self._generation
        if self._notice and text:
            notice, self._notice = self._notice, None
            # App settings can have downloaded the voice since.
            if not kokoro.is_downloaded():
                text = f"{notice} {text}"
        for sentence in split(text or ""):
            self._queue.put((generation, (sentence, volume)))

    def say_and_wait(self, text, timeout=60):
        """Say `text` and return once it has been heard to the end: True, or
        False if it was silenced, or not over within `timeout` seconds. Never
        on the speaker's own thread."""
        generation = self._generation
        reached = threading.Event()
        self.say(text)
        self._queue.put((generation, reached))
        deadline = time.monotonic() + timeout
        if not reached.wait(timeout):
            return False
        # The natural voice's last sentence is still playing when the queue
        # moves on: `KokoroChannel.speak` returns once it is queued, and so
        # does a screen reader's that cannot say when it has finished.
        while (self._still_heard() and generation == self._generation
               and time.monotonic() < deadline):
            time.sleep(0.05)
        return (generation == self._generation
                and time.monotonic() < deadline)

    @property
    def speaking(self):
        """Something is being said or is waiting to be. The natural voice
        returns from a sentence once it is queued for playing, so its player
        is asked too, or the last sentence counts as silence while heard."""
        return (self._talking or not self._queue.empty()
                or self._still_heard())

    def _still_heard(self):
        """A sentence `speak` has returned from is still being heard: queued
        in the natural voice's player, or in a screen reader."""
        return ((self._natural is not None and self._natural.playing)
                or bool(getattr(self._channel, "playing", False)))

    def prepare(self):
        """The user has started talking: load the natural voice while they do,
        so the reply does not wait for it."""
        if self._natural_ready:
            self._natural.prepare()

    def hold(self):
        """The microphone is open: say nothing until `release`. What is queued
        meanwhile waits, unless a silence drops it. Every path that opens the
        microphone must lead to `release`, or the assistant goes mute."""
        self._open.clear()

    def release(self):
        self._open.set()

    def silence(self):
        """Drop everything queued and stop the sentence being spoken. Safe
        from any thread."""
        self._generation += 1
        if self._natural is not None:
            self._natural.silence()
        channel = self._channel
        # A channel stopped by its poll is stopped on its own thread. The
        # others block inside a call that polls nothing, and their stop is
        # safe to send from here.
        if channel is not None and not channel.stops_by_poll:
            try:
                channel.silence()
            except Exception as exc:
                log(f"silencing {channel.name}: {exc!r}", name="voice")

    def close(self):
        self.silence()
        self._queue.put(None)
        self._open.set()

    def _speak(self, generation, item, interrupt=False):
        text, volume = item
        poll = lambda: generation != self._generation  # noqa: E731
        if (not self._natural_ready and not self._natural_failed
                and self._natural is not None and kokoro.is_downloaded()):
            # Downloaded since this speaker started, by App settings.
            self._natural_ready = True
        if self._natural_ready:
            try:
                self._natural.speak(text, poll=poll, volume=volume)
                return
            except kokoro.KokoroUnavailable:
                self._natural_ready = False
                self._natural_failed = True
                text = ("Claude's natural voice is not working, so the "
                        f"{SYSTEM_VOICE} is used. {text}")
        if self._channel is None:
            return
        if volume != 1.0 and self._channel.takes_volume:
            spoken = self._channel.speak(text, poll=poll, volume=volume)
        elif interrupt:
            spoken = self._channel.speak(text, interrupt=True, poll=poll)
        else:
            spoken = self._channel.speak(text, poll=poll)
        if (self._through_reader and spoken is False
                and generation == self._generation):
            # Cut off by the reader, not by `silence`: Control, or anything
            # else the reader speaks, such as a focus change, and it cannot
            # say which. Either stops the whole answer, as it stops any
            # speech: what is queued goes here, and what is still to come is
            # left unsaid by `ui.voice_turns`, which watches `cuts`.
            log("the screen reader cut a line off: the rest of the answer "
                "is dropped", name="voice")
            self._generation += 1
            self.cuts += 1

    def _run(self):
        with channels.speech_thread():
            self._serve()

    def _serve(self):
        try:
            self._channel = channels.system_voice(self._system_voice, self._rate)
            if self._through_reader:
                self._channel = ReaderChannel(
                    self._channel, _NO_READER.format(voice=SYSTEM_VOICE),
                    self._stop_reader)
            if self._channel is None:
                # The natural voice may still speak, once it is downloaded.
                log("no system voice available for the assistant",
                    name="voice")
            # Whether the item about to be spoken follows straight on from the
            # last, rather than starting after a silence. See `before_speaking`.
            run_on = False
            while True:
                if self._queue.empty():
                    run_on = False
                item = self._queue.get()
                if item is None:
                    return
                generation, text = item
                if isinstance(text, threading.Event):
                    text.set()      # see say_and_wait
                    continue
                # Set before the hold: a sentence taken off the queue and
                # waiting for the microphone is still waiting to be said.
                self._talking = True
                try:
                    self._open.wait()
                    if generation == self._generation:
                        if not run_on and self._before_speaking is not None:
                            self._before_speaking()
                        # Through the screen reader, the first sentence after
                        # a pause cuts off whatever the reader was reading.
                        self._speak(generation, text, interrupt=(
                            self._through_reader and not run_on))
                        run_on = True
                    else:
                        run_on = False
                except Exception:
                    # A failed sentence must not end the voice for good.
                    log("speaking: " + traceback.format_exc(), name="voice")
                finally:
                    self._talking = False
        finally:
            if self._natural is not None:
                self._natural.close()
            if self._channel is not None:
                self._channel.close()
