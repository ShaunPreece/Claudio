"""The listen lock: the microphone held open, every utterance transcribed and
handed on, until the user ends it or stops talking to it for long enough.

Owned by `VoiceService`, which turns it on and off from the keys and lends it
the recognizer. Utterances are transcribed one at a time, in the order they
were said, on a worker of the lock's own, so a second remark made while the
first is being recognised waits rather than being lost.

`handler` is told what happens, from the lock's threads:
    lock_ready(): the microphone is about to open. Returns True once it
        may, having shown or said anything that must come first; False
        to call the lock off (CANCELLED) before it began.
    lock_hotwords(): names Whisper should listen for, as a comma list.
    lock_listening(): the microphone is open and the start cue is playing, or
        is about to (`headset.play_start_cue`).
    lock_speech(): speech has been confirmed. Stop talking NOW. Returns
        where the words go, handed back with them.
    lock_quiet(): that speech has ended, and is about to be recognised.
        Called once for each `lock_speech`, on the same thread, unless the
        lock ends first.
    lock_heard(text, going_to): an utterance, transcribed. `going_to` is
        what `lock_speech` said.
    lock_muted(): whether the user has muted the lock, which plays no cue
        for words heard then.
    lock_nothing(reason): an utterance that turned out to hold no words.
    lock_moved(name): the system's default microphone changed, and the
        lock now listens through it.
    lock_ended(reason, message): the lock is off. `message` says why in
        words when it is LOST, else is None. Ended by the key, it comes
        after the `lock_heard` for everything still to be sent.
"""

import queue
import threading
import time

import numpy as np

import sounds
from applog import log

from . import headset, vad
from . import recognizer as rec
from .recorder import OpenMic, RecorderError
from .utterances import Utterances


# Why a lock ended.
KEY = "key"             # the voice key or the lock key
SPOKEN = "spoken"       # "stop listening"
IDLE = "idle"           # nothing said for the idle time
LOST = "lost"           # the microphone stopped
STOPPED = "stopped"     # voice itself was stopped or rebuilt
CANCELLED = "cancelled"  # called off before the microphone opened
CLOSED = "closed"       # the window it was talking to closed

_SILENCE = np.zeros(rec.SAMPLE_RATE // 2, dtype=np.float32)


class ListenLock:
    def __init__(self, transcribe, handler, quiet_after_s, idle_s, cue):
        """`transcribe(samples, hotwords)`: a `recognizer.Transcript`, or None
        when recognition is not available. `idle_s`: 0 never ends it for quiet.
        `cue`: played once the microphone is open, so the tone means the
        lock is listening, not that it was asked to."""
        self._transcribe = transcribe
        self._cue = cue
        self._handler = handler
        self._idle_s = idle_s
        self._cut = Utterances(rec.SAMPLE_RATE, quiet_after_s, self._is_speech,
                               self._voice_end)
        self._mic = OpenMic(
            self._cut, on_started=self._speech, on_heard=self._utterance,
            on_ended=handler.lock_quiet,
            on_lost=lambda message: self.end(LOST, message),
            on_moved=self._moved)
        self._said = queue.Queue()
        # Ended: no longer listening. Finished: `lock_ended` has been called,
        # which an end by the key holds back until what was heard is sent.
        self._ended = threading.Event()
        self._finished = threading.Event()
        self._end_lock = threading.Lock()
        # Set once `end` has decided whether what is still to be recognised
        # is sent (`_keep`, with `_ending` the arguments for `lock_ended`).
        self._decided = threading.Event()
        self._keep = False
        self._ending = None
        self._working = threading.Event()
        # Utterances queued and not yet handed on.
        self._unsent = 0
        self._unsent_lock = threading.Lock()
        self._last_heard = time.monotonic()
        # Where the utterance being heard is going. A part cut off at the
        # length limit keeps it.
        self._going_to = None

    @property
    def on(self):
        return not self._finished.is_set()

    def start(self):
        """Open the microphone once the handler is ready, on the lock's own
        thread. A microphone that cannot be opened ends the lock as LOST."""
        threading.Thread(target=self._open, name="voice-lock",
                         daemon=True).start()

    def _open(self):
        if not self._handler.lock_ready():
            self.end(CANCELLED)
            return
        # Loaded before the microphone opens: the first call takes about
        # half a second, which would otherwise come out of the first
        # interruption.
        started = time.monotonic()
        try:
            vad.speech_s(_SILENCE)
            log(f"listen lock: speech detector ready in "
                f"{time.monotonic() - started:.2f}s", name="voice")
        except Exception as exc:  # noqa: BLE001 - logged, and the user is told the lock could not start
            log(f"Silero did not load: {exc!r}", name="voice")
            self.end(LOST, "Listening could not start: the speech detector "
                           f"did not load. {exc}")
            return
        if self._ended.is_set():
            return
        try:
            self._mic.start()
        except RecorderError as exc:
            log(str(exc), name="voice")
            self.end(LOST, str(exc))
            return
        # An end while the microphone was opening has already said the lock
        # is off (`OpenMic.stop` waits for the open, then closes it), so
        # nothing may say it came on.
        if self._ended.is_set():
            return
        self._last_heard = time.monotonic()
        log("listen lock on", name="voice")
        headset.play_start_cue(self._cue, lambda: not self._ended.is_set())
        self._handler.lock_listening()
        if self._idle_s:
            threading.Thread(target=self._watch_idle, name="voice-lock-idle",
                             daemon=True).start()
        self._work()

    def end(self, reason, message=None):
        """Turn the lock off and say so once, however many ways it ends at
        the same moment. Ended by the key, everything heard and not yet
        handed on is recognised and sent first, the utterance being heard
        included: the user may press the key as they finish talking, before
        the quiet spell that ends an utterance, or because a noisy room never
        gives one. Any other end drops it."""
        with self._end_lock:
            if self._ended.is_set():
                return
            self._ended.set()
        # Once the microphone's thread has stopped, the utterances can be read.
        readable = self._mic.stop()
        if readable and self._cut.speaking:
            log(f"listen lock: ended while hearing speech that began "
                f"{time.monotonic() - self._last_heard:.1f}s before; "
                f"{self._cut.recent()}", name="voice")
        if reason == KEY and readable and self._working.is_set():
            rest = self._cut.flush()
            if rest is not None:
                self._queue(rest)
            with self._unsent_lock:
                self._keep = self._unsent > 0
        if self._keep:
            self._ending = (reason, message)
            log(f"listen lock: sending {self._unsent} heard before the key",
                name="voice")
        self._decided.set()
        self._said.put(None)
        if not self._keep:
            self._finish(reason, message)

    def _finish(self, reason, message):
        self._finished.set()
        log(f"listen lock off ({reason})", name="voice")
        self._handler.lock_ended(reason, message)

    def _dropping(self):
        """Whether what is still to be recognised is dropped: the lock has
        ended, and not by the key with something heard."""
        if not self._ended.is_set():
            return False
        self._decided.wait()
        return not self._keep

    def _queue(self, samples):
        with self._unsent_lock:
            self._unsent += 1
        self._said.put((samples, self._going_to))

    # ---- the microphone's thread -----------------------------------------

    @staticmethod
    def _is_speech(audio):
        """Silero's verdict, with what it turned down logged: a sentence the
        lock never heard leaves no other trace."""
        seconds = len(audio) / rec.SAMPLE_RATE
        speech = vad.speech_s(audio)
        if not speech:
            peak = float(np.abs(audio).max()) if len(audio) else 0.0
            log(f"not speech: {seconds:.2f}s, peak {peak:.4f}", name="voice")
        return speech > 0

    @staticmethod
    def _voice_end(audio):
        end = vad.voice_end(audio)
        if end is None:
            log(f"listen lock: {len(audio) / rec.SAMPLE_RATE:.1f}s of sound "
                "with no voice in it", name="voice")
        return end

    def _speech(self):
        self._last_heard = time.monotonic()
        # On the microphone's thread, which reads no sound until this
        # returns: logged, since a handler that blocks leaves the lock
        # hearing the user start and never finish.
        log("listen lock: speech started", name="voice")
        self._going_to = self._handler.lock_speech()
        log(f"listen lock: speech start handled in "
            f"{time.monotonic() - self._last_heard:.2f}s", name="voice")

    def _moved(self, name):
        if not self._ended.is_set():
            log(f"listen lock: now listening through {name}", name="voice")
            self._handler.lock_moved(name)

    def _utterance(self, samples):
        self._last_heard = time.monotonic()
        # Still speaking: a part cut off at the length limit, with no
        # `lock_speech` before the next.
        if not self._cut.speaking:
            self._handler.lock_quiet()
        if not self._handler.lock_muted():
            sounds.play_full("voice_lock_heard")
        self._queue(samples)

    # ---- the lock's own threads ------------------------------------------

    def _work(self):
        """Until the end's sentinel. Running, it is what calls `lock_ended`
        for an end that keeps what was heard (`end`)."""
        self._working.set()
        while True:
            item = self._said.get()
            if item is None:
                if self._keep:
                    self._finish(*self._ending)
                return
            if self._dropping():
                return
            samples, going_to = item
            try:
                result = self._transcribe(samples,
                                          self._handler.lock_hotwords())
            except Exception as exc:  # noqa: BLE001 - logged, and cued as nothing heard; one failure must not end the lock
                log(f"listen lock transcription failed: {exc!r}", name="voice")
                result = None
            if self._dropping():
                return
            if result is not None and result.text:
                self._handler.lock_heard(result.text, going_to)
            else:
                sounds.play_full("voice_none")
                self._handler.lock_nothing(
                    result.rejected if result is not None
                    else "recognition failed")
            with self._unsent_lock:
                self._unsent -= 1

    def _watch_idle(self):
        while not self._ended.wait(timeout=min(self._idle_s, 30)):
            if time.monotonic() - self._last_heard >= self._idle_s:
                self.end(IDLE)
                return

