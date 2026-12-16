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
