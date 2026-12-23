"""The listening half of voice: the trigger, one recording at a time, and
recognition on a worker thread.

The voice key starts a recording. It ends at the next press of the key, or by
itself once the user stops talking (`endpoint.EndOfSpeech`). What was
recognised goes to `on_heard`; a recording that produced nothing usable goes to
`on_nothing` with the reason. No wx here: callbacks arrive on voice's own
threads (the trigger, the recorder's, the model loader and the worker), and
the caller marshals.

A model already on disk is loaded in the background when the service starts,
so the first recording can begin at once; its transcription waits for the
load to finish. A model that is NOT on disk is left alone until `fetch_model`
asks for it: it is 140 megabytes or more on somebody else's connection, and
the voice key is easy to press by accident.

The listen lock key holds the microphone open instead (`lock.ListenLock`),
until either key is pressed again, the user says so, or nothing is said for
the idle time.
"""

import sys
import threading
import time

import sounds
from applog import log

from . import headset, keys, models, vad, voice_log
from . import lock as listen_lock
from . import recognizer as rec
from .endpoint import NOTHING_SAID, QUIET, EndOfSpeech
from .recorder import Recorder, RecorderError
from .trigger import Trigger


# Shorter than this is a stray press of the key, not speech. Not sent to
# Whisper, which would invent a word for it.
MIN_SPEECH_S = 0.4

# Proper nouns Whisper mishears without a hint: the system's screen reader
# among them.
HOTWORDS = ("Claudio, Claude, VoiceOver" if sys.platform == "darwin"
            else "Claudio, Claude, NVDA")


def _voice_end(audio):
    """`vad.voice_end` for a recording, which goes on without it: should
    Silero fail, the user is taken to be still talking, and the level alone
    ends the recording."""
    try:
        end = vad.voice_end(audio)
    except Exception as exc:  # noqa: BLE001 - the docstring says why
        log(f"Silero could not judge a recording: {exc!r}", name="voice")
        return len(audio)
    if end is None:
        log(f"recording: {len(audio) / rec.SAMPLE_RATE:.1f}s of sound with no "
            "voice in it", name="voice")
    return end


class VoiceService:
    def __init__(self, model, on_listening, on_heard, on_nothing, on_error,
                 on_status=None, on_ready=None, voice_key=None, on_closed=None,
                 wait_for_speech_s=0, quiet_after_s=0, lock_key=None,
                 lock_handler=None, lock_quiet_after_s=5, lock_idle_s=0):
        """
        on_listening(): a recording is about to start. Silence any speech
            NOW: the microphone is opening. Returns the name of the cue to
            play once it is open, or None to refuse the recording, there
            being nowhere for the words to go.
        on_closed(): the microphone has closed, whatever the reason. Called
            once for every on_listening that did not refuse, before the
            recording is transcribed.
        on_heard(text): what the user said.
        on_nothing(reason): the recording ended with nothing to send.
        on_error(message): voice cannot work (no microphone, no keyboard
            watch, no model). Phrased for the user.
        on_status(message): progress worth saying, such as a first download.
        on_ready(): the model is loaded and recordings are transcribed at once.
        voice_key: a `keys.VoiceKey`, the default when None.
        wait_for_speech_s, quiet_after_s: when the microphone closes by
            itself, see `EndOfSpeech`. 0 leaves it to the voice key.
        lock_key, lock_handler: the listen lock key, and what the lock tells
            (see `lock`), plus `lock_starting()`: the lock is about to open
            the microphone; the cue to play, or None to refuse. No lock
            without both.
        lock_quiet_after_s: the quiet that ends an utterance in the lock.
        lock_idle_s: how long without speech ends the lock, 0 for never.
        """
        self.model = model
        self._on_listening = on_listening
        self._on_heard = on_heard
        self._on_nothing = on_nothing
        self._on_error = on_error
        self._on_status = on_status or (lambda _message: None)
        self._on_ready = on_ready or (lambda: None)
        self._on_closed = on_closed or (lambda: None)
        self._recorder = Recorder()
        self._lock_handler = lock_handler
        self._lock_quiet_after_s = lock_quiet_after_s
        self._lock_idle_s = lock_idle_s
        self._listen_lock = None
        self._trigger = Trigger(
            self._on_trigger, voice_key or keys.DEFAULT,
            on_lock=self._on_lock_key if lock_handler else None,
            lock_key=lock_key)
        self._wait_for_speech_s = wait_for_speech_s
        self._quiet_after_s = quiet_after_s
        self._endpoint = None
        # Counts recordings, so an ending reported late is not applied to
        # the next one.
        self._generation = 0
        self._recognizer = None
        self._loading = False
        self._loaded = threading.Event()
        self._lock = threading.Lock()
        self._busy = False         # a recording is being transcribed
        self._stopped = False

    def start(self):
        """Raises TriggerError if the keyboard cannot be watched."""
        self._trigger.start()
        if self._trigger.lock_error:
            log(self._trigger.lock_error, name="voice")
            self._on_status(self._trigger.lock_error)
        if models.is_downloaded(self.model):
            self._begin_load()

    def fetch_model(self):
        """Download the speech recognition model and load it. Only ever
        called with the user's yes."""
        self._begin_load()

    @property
    def model_ready(self):
        """Recordings can be transcribed, or will be as soon as the load
        finishes. False means the model is not on this PC and nobody has
        asked for it yet.

        A model downloaded since the service started, by App settings, is
        loaded now rather than offered for download again."""
        if not self._loading and models.is_downloaded(self.model):
            self._begin_load()
        return self._loading

    def _begin_load(self):
        if self._loading:
            return
        self._loading = True
        # Cleared as well as set: a load that failed can be asked for again.
        self._loaded.clear()
        threading.Thread(target=self._load, name="voice-load",
                         daemon=True).start()

    @property
    def locked(self):
        return self._listen_lock is not None and self._listen_lock.on

    def end_lock(self, reason=listen_lock.SPOKEN):
        """Turn the listen lock off, if it is on. Any thread."""
        if self._listen_lock is not None:
            self._listen_lock.end(reason)

    def stop(self):
        self._stopped = True
        self.end_lock(listen_lock.STOPPED)
        self._trigger.stop()
        if self._recorder.recording:
            self._recorder.stop()
            self._on_closed()

    # ---- loading ---------------------------------------------------------

    def _load(self):
        try:
            if not models.is_downloaded(self.model):
                self._on_status(
                    "Downloading the speech recognition model. This happens "
                    "once and can take a minute.")
                models.download(self.model)
            self._recognizer = rec.Recognizer(self.model, hotwords=HOTWORDS)
            log(f"model {self.model} loaded, warm-up "
                f"{self._recognizer.warmup_s:.2f}s", name="voice")
            if not self._stopped:
                self._on_ready()
        except Exception as exc:
            # Asked for again by the next press of the key, download and all.
            self._loading = False
            log(f"model {self.model} failed: {exc!r}", name="voice")
            self._on_error(
                "The speech recognition model could not be loaded, so voice "
                f"is not available. {exc}")
        finally:
            self._loaded.set()

    # ---- the trigger thread ----------------------------------------------

    def _on_trigger(self):
        if self._stopped:
            return
        if self.locked:
            self.end_lock(listen_lock.KEY)
            return
        with self._lock:
            if self._recorder.recording:
                self._finish("voice key")
                return
            if self._busy:
                # Still working out the last one. A cue rather than silence,
                # so the press is not mistaken for a dead key.
                sounds.play_full("voice_none")
                return
            cue = self._on_listening()
            if cue is None:
                return
            self._generation += 1
            generation = self._generation
            self._endpoint = EndOfSpeech(
                rec.SAMPLE_RATE, self._wait_for_speech_s, self._quiet_after_s,
                _voice_end)
            try:
                self._recorder.start(
                    self._endpoint,
                    lambda reason: self._ended(generation, reason))
            except RecorderError as exc:
                log(str(exc), name="voice")
                self._on_closed()
                self._on_error(str(exc))
                return
            headset.play_start_cue(
                cue, lambda: (generation == self._generation
                              and self._recorder.recording))

    def _on_lock_key(self):
        if self._stopped:
            return
        if self.locked:
            self.end_lock(listen_lock.KEY)
            return
        with self._lock:
            if self._recorder.recording:
                # Dropped rather than sent: the lock is about to hear it
                # said again, if it was meant.
                self._generation += 1
                self._recorder.stop()
                self._on_closed()
                self._on_nothing("the listen lock key")
            cue = self._lock_handler.lock_starting()
            if cue is None:
                return
            self._listen_lock = listen_lock.ListenLock(
                self._recognise, self._lock_handler, self._lock_quiet_after_s,
                self._lock_idle_s, cue)
            self._listen_lock.start()

    def _ended(self, generation, reason):
        """The recording ended itself. On the recorder's thread."""
        if self._stopped:
            return
        with self._lock:
            # The key may have closed it, and opened another, meanwhile.
            if generation == self._generation and self._recorder.recording:
                self._finish(reason)

    def _finish(self, reason):
        """Close the microphone and transcribe. Called holding the lock."""
        audio = self._recorder.stop()
        self._on_closed()
        endpoint = self._endpoint
        if reason == QUIET:
            audio = endpoint.trimmed(audio)
        # The levels are what the thresholds in `endpoint` are tuned from.
        log(f"microphone closed ({reason}), room {endpoint.room:.4f}, "
            f"loudest speech {endpoint.peak:.4f}, "
            f"{endpoint.speech_s:.2f}s of speech", name="voice")
        sounds.play_full("voice_stop")
        if reason == NOTHING_SAID:
            # Not sent to Whisper, which writes words into silence: "Thank
            # you.", or the hotwords repeated ("Claudio, NVDA, NVDA").
            self._nothing(reason)
            return
        self._busy = True
        threading.Thread(target=self._transcribe, args=(audio,),
                         name="voice-transcribe", daemon=True).start()

    # ---- the worker thread -----------------------------------------------

    def _recognise(self, audio, more_hotwords=""):
        """A `recognizer.Transcript` for `audio`, or None while recognition
        is unavailable (`on_error` has said why). Waits for the model."""
        seconds = len(audio) / rec.SAMPLE_RATE
        if seconds < MIN_SPEECH_S:
            return rec.Transcript("", int(seconds * 1000), 0,
                                  rejected=f"too short ({seconds:.1f}s)")
        self._loaded.wait()
        if self._recognizer is None:
            return None
        started = time.perf_counter()
        result = self._recognizer.transcribe(audio, more_hotwords)
        log(f"{result.audio_ms} ms heard in "
            f"{int((time.perf_counter() - started) * 1000)} ms: "
            + (voice_log.words(result.text) if result.text
               else f"rejected, {result.rejected}"), name="voice")
        for seg in result.segments:
            if seg.dropped:
                log(f"  dropped {voice_log.words(seg.text)}: {seg.dropped}",
                    name="voice")
        return result

    def _transcribe(self, audio):
        try:
            result = self._recognise(audio)
            if result is None:
                return
            if result.text:
                self._on_heard(result.text)
            else:
                self._nothing(result.rejected)
        except Exception as exc:
            log(f"transcription failed: {exc!r}", name="voice")
            self._nothing(f"recognition failed: {exc}")
        finally:
            self._busy = False

    def _nothing(self, reason):
        sounds.play_full("voice_none")
        self._on_nothing(reason)
