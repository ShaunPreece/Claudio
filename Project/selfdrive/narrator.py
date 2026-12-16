"""The narration policy for a Self Drive run: what gets said, and when.

Where the words come out is the system's speech channels' problem
(`voice.channels`). This module owns the rules:

  - ANNOUNCE BEFORE ACTING, and let the words land first. The announcement is
    the user's only chance to stop something.
  - IF IT CANNOT SPEAK, IT MUST NOT DRIVE. Every failure raises NarrationError;
    a step that swallowed one would move the mouse in silence. Never
    `except Exception: pass` around an announcement either: log it, or a
    working pause goes silent with nothing to say why.
  - BRACKET EVERY DRIVE. Say what is about to happen, say when driving has
    finished, and put focus back, the last two in a `finally`.
"""

import queue
import threading
import time

import sounds
from applog import log as _log
from system_names import OS_NAME
from voice import channels as speech_channels


# Cue names in sounds.py: a step about to be taken, a question about to open,
# the user's own input noticed, and a picture being taken.
CUE_STEP = "drive_step"
CUE_ASK = "drive_ask"
CUE_ACK = "drive_ack"
CUE_TURN_DONE = "drive_turn_done"
CUE_SHUTTER = "drive_shutter"


def as_intent(description):
    """"type the poem" into "I will type the poem". Without it an announcement
    sounds like an instruction TO the user."""
    text = (description or "").strip().rstrip(".")
    if not text:
        return "I will act"
    first = text.split(maxsplit=1)[0]
    # An acronym or a capitalised name keeps its case.
    if not first.isupper():
        text = text[0].lower() + text[1:]
    return f"I will {text}"


# Words per minute assumed when a channel cannot say it has finished speaking
# (JAWS, and NVDA before 2024.1), to hold an unasked action back until its
# announcement has plausibly been heard. Erring slow costs a pause; erring fast
# acts during the announcement.
ASSUMED_WPM = 160

# Added to every estimated utterance, so there is a moment to reach for abort
# after the last word.
REACTION_SECONDS = 0.5


class NarrationError(RuntimeError):
    """Speech did not happen. The caller must abandon the action, not continue."""


class Aborted(RuntimeError):
    """The user stopped the run. Unwind it, do not act further."""


class Narrator:
    """Speaks for a run, on a thread of its own.

    A channel may belong to the thread that made it (SAPI and JAWS are COM
    objects), so every line is spoken on this one. Callers hand over text and
    wait.

    EVERY MODE ANNOUNCES. The silent drive, for recording a demo, is the one
    exception, and must stay the only one.

    A SILENT narrator says only the lines marked `aloud` and plays only cues
    marked so: the errors, and the answers to the user's own keys. A stray key
    pauses the run, and an unspoken pause is a run that waits for ever. A line
    it drops never silences the user's screen reader, so the reader is heard
    alone, which is what a recorded demo needs. Speech is still required.
    Routing the voice to an output device the recording leaves out is no
    substitute: the reader is still silenced before every line, which chops
    its speech in the recording.
    """

    def __init__(self, channel=None, voice_name=None, rate=None, silent=False):
        self.silent = bool(silent)
        self._channel = (channel
                         or speech_channels.system_voice(voice_name, rate))
        # The user's screen reader, held only so it can be told to stop talking.
        # None when they are not running one, or when it is what we speak
        # through, in which case speaking already interrupts it.
        self._silencer = None
        if self._channel is None:
            raise NarrationError(
                "No way to speak was found, so Self Drive will not start. "
                f"{OS_NAME}'s own speech is normally always available."
            )
        self._requests = queue.Queue()
        # Held while a line is queued and while shutdown queues the sentinel.
        self._queue_lock = threading.Lock()
        # How long nothing has been said, for the thinking tick (`quiet_for`).
        self._quiet_since = time.monotonic()
        self._pending = 0
        self._quiet_lock = threading.Lock()
        # While set, an urgent line queues instead of purging. See say().
        self._protecting = False
        # Set when something urgent arrives, to cut short the utterance being
        # spoken RIGHT NOW: dropping the queue does not reach the sentence the
        # channel is already inside.
        self._supersede = threading.Event()
        self._abort = threading.Event()
        self._started = threading.Event()
        self._start_error = None
        self._stopping = False
        self._thread = threading.Thread(
            target=self._run, name="selfdrive-narrator", daemon=True
        )
        self._thread.start()
        self._started.wait()
        if self._start_error is not None:
            raise NarrationError(f"Could not start speech: {self._start_error}")
        # Logged once per run: having no silencer is invisible from outside and
        # sounds like the interrupt being broken. In a frozen build the usual
        # cause is a missing nvdaControllerClient.dll.
        _log(f"speech: saying through {self._channel.name}, silencing "
             f"{self._silencer.name if self._silencer else 'NOTHING'}")

    @property
    def channel_name(self):
        return self._channel.name

    def quiet_for(self):
        """Seconds since anything was last said, and 0 while anything is
        queued or speaking."""
        with self._quiet_lock:
            if self._pending:
                return 0.0
            return time.monotonic() - self._quiet_since

    # ---- public API ------------------------------------------------------

    def say(self, text, interrupt=False, cue=None, wait=True, urgent=False,
            aloud=False):
        """Speak `text`, returning once the channel has taken it.

        On the system voice and on NVDA that means once it has actually been
        said. On JAWS it means once it has been queued, because JAWS will not
        tell us more than that. Use `announce` where an action follows immediately and
        the gap has to be real.

        `interrupt` is about the user's SCREEN READER and the channel's own
        queue. It is NOT destructive to our own queued announcements and must
        not become so: nearly every line sets it, from threads that do not
        share the run lock, and they would cancel one another.

        `urgent` IS destructive: it drops the queue and cuts the sentence in
        progress. Only the pause and the abort use it.

        The screen reader is silenced before EVERY utterance, interrupt or not
        (`_silence_reader`).

        `aloud` speaks the line even when the narrator is silent.

        Returns False if the line was not spoken: superseded, or dropped by a
        silent narrator. Returns None for an empty line, which is not queued.
        """
        text = (text or "").strip()
        if not text:
            return
        if self._stopping:
            raise NarrationError("Narration is shut down.")
        if self.silent and not aloud:
            # Still raises after an abort: a step's announcement raising is
            # what stops the step behind it.
            if self._abort.is_set():
                raise Aborted(f"Aborted during: {text}")
            _log(f"silent: {text[:70]!r}")
            return False
        if urgent and self._protecting:
            # Nothing preempts the opening block.
            urgent = False
        if urgent:
            self._drop_pending()
            self._supersede.set()
        if cue:
            self._cue(cue)
        done = threading.Event()
        box = {}
        with self._queue_lock:
            # Checked again under the lock `shutdown` takes: a line queued
            # behind the sentinel is never spoken, and its caller waits for
            # ever.
            if self._stopping:
                raise NarrationError("Narration is shut down.")
            with self._quiet_lock:
                self._pending += 1
            self._requests.put((text, bool(interrupt), done, box))
        if not wait:
            return True
        done.wait()
        if box.get("error") is not None:
            raise NarrationError(box["error"])
        if box.get("aborted"):
            raise Aborted(f"Aborted during: {text}")
        return not box.get("dropped")

    def _drop_pending(self):
        """Throw away anything queued but not yet started, releasing the
        callers waiting on it."""
        dropped = 0
        while True:
            try:
                request = self._requests.get_nowait()
            except queue.Empty:
                break
            if request is None:
                # The shutdown sentinel, which must still reach the thread.
                self._requests.put(None)
                break
            _text, _interrupt, done, box = request
            box["dropped"] = True
            done.set()
            dropped += 1
        if dropped:
            with self._quiet_lock:
                self._pending = max(0, self._pending - dropped)

    def announce(self, text, interrupt=False, cue=CUE_STEP, urgent=False,
                 aloud=False):
        """Speak `text` and do not return until it has plausibly been heard.

        Exact where the channel can say when it finished (the system voice,
        NVDA 2024.1 or newer); estimated from ASSUMED_WPM otherwise.
        """
        if not self.say(text, interrupt=interrupt, cue=cue, urgent=urgent,
                        aloud=aloud):
            # Not spoken, so nothing to wait out.
            return
        if self._channel.blocks_until_spoken:
            return
        self._settle(text)

    def protect(self, on):
        """Stop urgent lines purging the queue while the opening block is being
        said."""
        self._protecting = bool(on)

    def cue(self, name, aloud=False):
        """Play a cue on its own, with no words after it."""
        if aloud or not self.silent:
            self._cue(name)

    def _cue(self, name):
        """Play a cue and let it finish, so it does not land on the first
        word."""
        length = sounds.play_full(name)
        if length:
            time.sleep(length)

    def abort(self):
        """Cut off the current utterance and drop anything queued.

        Called from whichever thread stopped the run, so it only sets an event
        and silences the channel; everything else happens on the narration
        thread.
        """
        self._abort.set()
        self._silence_channel()

    def hush(self):
        """Cut off the line being spoken, because something the user did has
        made it pointless. Unlike `abort`, the lines after it still speak.

        THE QUEUE IS KEPT: a step's announcement waiting behind the line is
        what tells the user the step is happening, and dropped, the step would
        act unheard. The channel is silenced as well as superseded, since
        NVDA's synchronous speak never polls and only a cancel from another
        thread ends it.
        """
        self._supersede.set()
        self._silence_channel()

    def _silence_channel(self):
        """Cut our own voice off. Reached from other threads, so a failure is
        logged rather than raised into them."""
        try:
            self._channel.silence()
        except Exception as exc:
            _log(f"silence: {self._channel.name} could not stop: {exc}")

    def fall_silent(self):
        """Drop everything queued and cut the line being spoken, for a pause:
        the user has gone to do something else and wants silence."""
        self._drop_pending()
        self.hush()

    def clear_abort(self):
        """Re-arm after an abort, so the next run can speak."""
        self._abort.clear()

    def shutdown(self):
        with self._queue_lock:
            if self._stopping:
                return
            self._stopping = True
            self._requests.put(None)

    # ---- internals -------------------------------------------------------

    def _settle(self, text):
        """Wait out an utterance we cannot time, watching for abort."""
        words = max(1, len(text.split()))
        deadline = time.monotonic() + words / ASSUMED_WPM * 60.0 + REACTION_SECONDS
        while time.monotonic() < deadline:
            if self._abort.is_set():
                raise Aborted(f"Aborted during: {text}")
            time.sleep(0.05)

    def _run(self):
        try:
            with speech_channels.speech_thread():
                self._serve()
        except Exception as exc:
            # Only readying the thread can raise here: `_serve` reports its own.
            if not self._started.is_set():
                self._start_error = exc
                self._started.set()
            else:
                raise

    def _serve(self):
        # Found HERE, on the thread that silences, because a JAWS connection
        # works only on the thread that made it.
        try:
            self._silencer = speech_channels.silencer(
                excluding=self._channel.name)
        except Exception as exc:
            _log(f"silence: could not look for a screen reader: {exc}")
        self._started.set()
        try:
            while True:
                request = self._requests.get()
                if request is None:
                    break
                text, interrupt, done, box = request
                try:
                    if self._abort.is_set():
                        box["aborted"] = True
                    else:
                        # Cleared before speaking: a supersede that arrives
                        # while this speaks is meant for it.
                        self._supersede.clear()
                        self._silence_reader()
                        started = time.monotonic()
                        # The start as well as the end, so the line can be
                        # set against the screen reader's own transcript.
                        _log(f"saying: {text[:70]!r}")
                        self._speak(text, interrupt, box)
                        _log(f"said {time.monotonic() - started:.1f}s"
                             f"{' DROPPED' if box.get('dropped') else ''}"
                             f"{' ABORTED' if box.get('aborted') else ''}"
                             f": {text[:70]!r}")
                except Exception as exc:
                    box["error"] = str(exc)
                finally:
                    with self._quiet_lock:
                        self._pending -= 1
                        self._quiet_since = time.monotonic()
                    done.set()
        finally:
            self._channel.close()

    def _silence_reader(self):
        """Stop the user's screen reader talking, so ours is heard.

        ON THE NARRATION THREAD, immediately before we speak. Silenced when the
        line is queued, the reader has started again by our turn.

        Never silences us: the silencer is None when the reader is also our
        narration channel.
        """
        if self._silencer is None:
            return
        try:
            self._silencer.silence()
        except Exception as exc:
            # A reader closed mid-run. Dropping the silencer is permanent, so
            # it is logged.
            _log(f"silence: {self._silencer.name} refused, dropping it: {exc}")
            self._silencer = None

    def _cut_short(self):
        """Should the utterance being spoken stop now? Polled by the channel."""
        return self._abort.is_set() or self._supersede.is_set()

    def _poll_for(self, text):
        """The channel's poll for one line. Where the reader is a separate
        voice it can start again mid-line, such as VoiceOver describing the
        window a step has just brought forward, and the silence before the
        line does not cover that, so the reader is silenced again then."""
        if self._silencer is None or not self._channel.stops_by_poll:
            return self._cut_short
        watch = speech_channels.reader_watch(text)

        def poll():
            if watch.started():
                self._silence_reader()
            return self._cut_short()
        return poll

    def _speak(self, text, interrupt, box):
        if self._channel.blocks_until_spoken:
            spoken = self._channel.speak(text, interrupt,
                                         poll=self._poll_for(text))
            if self._supersede.is_set() and not self._abort.is_set():
                # Cut off on purpose for something urgent: neither a failure
                # nor an abort.
                box["dropped"] = True
                return
            # THE ABORT EVENT IS THE AUTHORITY, not the channel's answer. After
            # an interrupt NVDA returns ERROR_CANCELLED whether or not it spoke,
            # so a failure then describes the utterance it replaced. Any other
            # failure is the channel's (NVDA restarting, say), and reported
            # as an abort it would close the drive as if the user stopped it.
            if self._abort.is_set():
                box["aborted"] = True
            elif not spoken and not interrupt:
                box["error"] = (f"The {self._channel.name} channel did not "
                                f"speak the line.")
        else:
            self._channel.speak(text, interrupt)


class Bracket:
    """The opening line and the closing line of a drive, and the focus
    restore, as a context manager.

        with Bracket(narrator, "The task is ...", restore=restore_fn):
            ...
    """

    def __init__(self, narrator, what, restore=None):
        self._narrator = narrator
        self._what = what
        self._restore = restore

    def __enter__(self):
        self._narrator.announce(self._what)
        return self._narrator

    def __exit__(self, exc_type, exc, tb):
        try:
            if exc_type is Aborted:
                # RE-ARM FIRST: while the abort flag is set every utterance
                # raises, "Stopped." included.
                self._narrator.clear_abort()
                self._narrator.say("Stopped.", interrupt=True, aloud=True)
            elif exc_type is not None:
                self._narrator.say("Stopped, something went wrong.",
                                   interrupt=True, aloud=True)
            else:
                self._narrator.say("Finished driving.")
        except (NarrationError, Aborted) as exc:
            # Raising here would replace the real exception.
            _log(f"bracket: closing line not spoken: {exc}")
        finally:
            if self._restore is not None:
                self._restore()
        return False
