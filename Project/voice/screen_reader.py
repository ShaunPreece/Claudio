"""The user's screen reader, reached from the background Claudio for the listen
lock: stopped mid-sentence for barge-in, and given the lock's own lines when it
is talking to a Claudio window, whose replies the reader speaks. Those lines
in the assistant's voice would be a second voice for one window. The readers
are the system's (`voice.channels`).

The work is done on threads of its own, so the microphone's thread, where
speech is noticed, never waits on a screen reader: a call that hangs there
leaves the lock deaf. Speaking and silencing share one thread, readied by
`channels.speech_thread` (JAWS's connection belongs to the thread that made
it). A reader whose line holds that thread to its end (NVDA 2024.1 or newer)
is `channels.SILENCED_ALONE`, silenced from a thread of its own, or a silence
queued behind the line would arrive too late.
"""

import queue
import threading
import time
import traceback

from applog import log

from . import channels


# How fast a reader is assumed to speak when it cannot say when it has
# finished (JAWS, VoiceOver), for `say(wait=True)`. Fast, so the microphone
# is not held shut long after the line is over.
_WORDS_PER_S = 3.5

# How long `say` waits to hear whether a reader took the line at all.
_TAKEN_S = 2


def reading_time(text):
    """How long a reader that cannot say when it has finished is taken to
    need for `text`, in seconds."""
    return len(text.split()) / _WORDS_PER_S


class _Say:
    """One `say` request. `took` is settled under `lock` exactly once: by the
    reader thread, with whether a reader took the line, or by `say` giving up,
    which marks it abandoned so the line is never spoken late."""

    def __init__(self, text, wait):
        self.text = text
        self.wait = wait
        self.lock = threading.Lock()
        self.took = None
        self.abandoned = False
        self.taken = threading.Event()
        self.spoken = threading.Event()


class ScreenReader:
    def __init__(self):
        self._requests = queue.Queue()
        self._thread = None
        self._start_lock = threading.Lock()
        self._alone = None
        self._alone_thread = None
        # Set by `silence`, cleared by the alone thread as it acts on it, so
        # silences asked for while one is in progress become one more.
        self._alone_wanted = threading.Event()
        self._closing = False

    def silence(self):
        """Stop the screen reader now. Returns at once."""
        alone = channels.SILENCED_ALONE
        if alone is not None:
            with self._start_lock:
                if self._alone_thread is None:
                    self._alone_thread = threading.Thread(
                        target=self._run_alone,
                        name="voice-screen-reader-alone", daemon=True)
                    self._alone_thread.start()
            self._alone_wanted.set()
        # Every other reader, and the key tap when no reader can be reached.
        # The alone reader is left out only while it is running, which its
        # own thread then silences.
        self._post(("silence", alone.name if alone is not None else None))

    def say(self, text, wait=False):
        """Speak `text` through the screen reader. False if none can take it,
        so the caller says it some other way. `wait`: return once it has been
        spoken, or should have been by an estimate (JAWS, VoiceOver). Never
        on this object's own thread."""
        request = _Say(text, wait)
        self._post(("say", request))
        if not request.taken.wait(_TAKEN_S):
            with request.lock:
                if request.took is None:
                    request.abandoned = True
                    return False
        if not request.took:
            return False
        if wait:
            request.spoken.wait(60)
        return True

    def speak(self, text, fallback=None):
        """Speak `text` through the screen reader without waiting for
        anything, for a caller on a GUI thread. With none to take it,
        `fallback(text)` is called instead, on this object's thread."""
        self._post(("speak", text, fallback))

    def close(self):
        with self._start_lock:
            if self._thread is not None:
                self._requests.put(None)
                self._thread = None
            if self._alone_thread is not None:
                self._closing = True
                self._alone_wanted.set()
                self._alone_thread = None

    def _alone_channel(self):
        if self._alone is None:
            self._alone = channels.SILENCED_ALONE()
        return self._alone

    def _post(self, request):
        with self._start_lock:
            if self._thread is None:
                self._thread = threading.Thread(target=self._run,
                                                name="voice-screen-reader",
                                                daemon=True)
                self._thread.start()
        self._requests.put(request)

    def _run(self):
        with channels.speech_thread():
            while True:
                request = self._requests.get()
                if request is None:
                    return
                try:
                    if request[0] == "silence":
                        _silence(*request[1:])
                    elif request[0] == "speak":
                        _speak(*request[1:])
                    else:
                        _say(*request[1:])
                except Exception:
                    log("screen reader: " + traceback.format_exc(),
                        name="voice")

    def _run_alone(self):
        while True:
            self._alone_wanted.wait()
            self._alone_wanted.clear()
            if self._closing:
                return
            reader = self._alone_channel()
            try:
                if reader.available():
                    reader.silence()
            except OSError:
                # A ctypes call into the controller client raises OSError
                # when the client itself faults.
                log("screen reader: " + traceback.format_exc(), name="voice")


class ReaderChannel:
    """The assistant's voice as the user's own screen reader: a channel for
    `voice.speaker`, used on the speaker's thread, so JAWS's connection is
    made there.

    The reader is found again for each sentence, since one can be started
    or quit while the assistant runs. With none to take the line (Narrator,
    which has no API, or no reader at all) the sentence goes to `fallback`,
    the system voice, the first of them after `notice`, which says why.

    A READER THAT CANNOT SAY WHEN IT HAS FINISHED (JAWS, or NVDA older than
    2024.1) IS HANDED EACH SENTENCE AT ONCE, to queue behind the last. Waiting
    out `reading_time` per sentence instead left a gap after each one as long
    as the estimate's error, which at a screen reader user's usual rate is
    most of it, and Control then stopped only the sentence it fell in. Queued
    in the reader, Control clears the whole answer, as it would any speech.
    `playing` still follows the estimate, summed over the queue, so
    `say_and_wait` and the microphone wait for the speech, not the queue.

    A reader that does say (NVDA 2024.1 or newer) is given one sentence at a
    time, each line returning when it is over, and `speak` answers False for
    a line cut off: the speaker then drops the rest of the answer, so
    Control there stops the whole answer too.

    Silencing such a reader from another thread needs `stop_reader`, a
    silence that is safe from any thread (`ScreenReader.silence`): JAWS's
    connection belongs to the thread that made it."""

    name = "screen reader"
    blocks_until_spoken = True
    # NVDA's blocking line polls nothing, so `silence` is sent from another
    # thread, which its controller client allows (`channels.SILENCED_ALONE`).
    stops_by_poll = False
    takes_volume = False

    def __init__(self, fallback=None, notice=None, stop_reader=None):
        self._fallback = fallback
        self._notice = notice
        self._fell_back = False
        self._stop_reader = stop_reader
        self._current = None
        # When a queue handed to a reader that cannot say when it has
        # finished is estimated to end, by the monotonic clock.
        self._until = 0.0

    @property
    def playing(self):
        return time.monotonic() < self._until

    def available(self):
        return _reader() is not None or (
            self._fallback is not None and self._fallback.available())

    def speak(self, text, interrupt=False, poll=None):
        reader = _reader()
        if reader is None:
            return self._speak_fallback(text, interrupt, poll)
        if interrupt and self.playing:
            # Still reading the last answer's queue: the interrupt is for
            # what the reader was reading for the user, never for Claude's
            # own sentence before. The speaker takes an empty queue for a
            # pause, and a reply streamed a few words at a time empties it
            # between sentences, so without this each new sentence cut the
            # one being read.
            interrupt = False
        self._current = reader
        try:
            spoken = reader.speak(text, interrupt=interrupt)
        finally:
            self._current = None
        if not reader.blocks_until_spoken:
            self._until = (max(self._until, time.monotonic())
                           + reading_time(text))
            return True
        # NVDA answers its blocking line with an error when it was cut off,
        # by the user's Control or by `silence`: the speaker tells the two
        # apart.
        return bool(spoken)

    def silence(self):
        reader = self._current
        if reader is not None and reader.blocks_until_spoken:
            reader.silence()
        if self.playing:
            self._until = 0.0
            if self._stop_reader is not None:
                self._stop_reader()

    def close(self):
        if self._fallback is not None:
            self._fallback.close()

    def _speak_fallback(self, text, interrupt, poll):
        if self._fallback is None:
            return False
        if not self._fell_back:
            self._fell_back = True
            if self._notice and not self._fallback.speak(
                    self._notice, interrupt=interrupt, poll=poll):
                return False
            interrupt = False
        return self._fallback.speak(text, interrupt=interrupt, poll=poll)


def _silence(excluding):
    # Found afresh each time: readers are started and quit mid-session, and
    # finding one costs a window lookup. A running reader named `excluding`
    # is left out, and so is the Ctrl tap, which would cut off its line.
    silencer = channels.silencer(excluding)
    if silencer is not None:
        silencer.silence()


def _reader():
    return channels.reader()


def _speak(text, fallback):
    reader = _reader()
    if reader is not None:
        reader.speak(text)
    elif fallback is not None:
        fallback(text)


def _say(request):
    with request.lock:
        if request.abandoned:
            return
    reader = None
    try:
        reader = _reader()
    finally:
        with request.lock:
            if not request.abandoned:
                request.took = reader is not None
                request.taken.set()
    if request.abandoned or reader is None:
        request.spoken.set()
        return
    try:
        reader.speak(request.text)
    except BaseException:
        request.spoken.set()
        raise
    if request.wait and not reader.blocks_until_spoken:
        # Timed off this thread, so a silence queued behind the line is not
        # held up by the estimate.
        timer = threading.Timer(reading_time(request.text),
                                request.spoken.set)
        timer.daemon = True
        timer.start()
    else:
        request.spoken.set()
