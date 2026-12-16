"""Microphone capture: one push-to-talk recording (`Recorder`), or the
listen lock's always-open stream (`OpenMic`)."""

import queue
import threading
import time
import traceback

import numpy as np

from applog import log

from . import audio_streams
from . import utterances as cut
from .recognizer import SAMPLE_RATE


# A recording left running by an accidental trigger is cut off here rather
# than growing without limit. Whisper itself works in 30 second windows.
MAX_SECONDS = 120

TIME_LIMIT = "time limit"

# What `OpenMic`'s reading thread gets when no block came in time.
_NOTHING = object()


class RecorderError(RuntimeError):
    """The microphone could not be opened."""


def _open_input(callback, movable=False, on_moved=None):
    """A started stream from the default input device, in the format Whisper
    takes: float32 mono at SAMPLE_RATE. Raises RecorderError."""
    try:
        return audio_streams.open_input(
            callback, SAMPLE_RATE, movable=movable, on_moved=on_moved,
            channels=1, dtype="float32")
    except Exception as exc:
        raise RecorderError(f"Could not open the microphone: {exc}") from exc


class Recorder:
    """Records from the default input device between `start` and `stop`, or
    until it ends itself: at `MAX_SECONDS`, or when its `EndOfSpeech` hears
    the user stop."""

    def __init__(self):
        self._stream = None
        self._chunks = []
        self._frames = 0
        self._lock = threading.Lock()
        self._endpoint = None
        self._on_end = None

    @property
    def recording(self):
        return self._stream is not None

    def start(self, endpoint=None, on_end=None):
        """`on_end(reason)` is called once, on a thread of its own, if the
        recording ends itself. The caller still calls `stop`."""
        self._chunks = []
        self._frames = 0
        self._endpoint = endpoint
        self._on_end = on_end
        self._stream = _open_input(self._on_audio)

    def stop(self):
        """Close the microphone and return the recording as float32 mono at
        SAMPLE_RATE, which is exactly what Whisper takes."""
        stream, self._stream = self._stream, None
        if stream is not None:
            stream.close()
        with self._lock:
            chunks, self._chunks = self._chunks, []
            self._on_end = None
        if not chunks:
            return np.zeros(0, dtype=np.float32)
        return np.concatenate(chunks)[:, 0]

    def _on_audio(self, indata, frames, _time, _status):
        # PortAudio's thread. Copy and return at once: any delay here drops
        # frames, which corrupts the audio rather than merely delaying it. A
        # stream cannot be stopped from its own callback, so an ending is
        # handed to a thread.
        with self._lock:
            if self._frames >= MAX_SECONDS * SAMPLE_RATE:
                return
            block = indata.copy()
            self._chunks.append(block)
            self._frames += frames
            reason = None
            if self._frames >= MAX_SECONDS * SAMPLE_RATE:
                reason = TIME_LIMIT
            elif self._endpoint is not None:
                reason = self._endpoint.feed(block[:, 0])
            if reason and self._on_end is not None:
                on_end, self._on_end = self._on_end, None
                threading.Thread(target=on_end, args=(reason,),
                                 name="voice-end", daemon=True).start()


class OpenMic:
    """The listen lock's microphone: one stream from the default input device
    for as long as the lock is on, cut into utterances (`Utterances`) on a
    thread of its own.

    `on_started()` as speech is confirmed and `on_heard(samples)` as each
    utterance ends, both on that thread. `on_lost(message)` once, if the
    device stops delivering sound (unplugged, or taken by another app in
    exclusive mode) and no other default has taken its place.
    `on_moved(name)` when the stream has moved to a new default microphone
    (`audio_streams`), on whichever thread found the change."""

    # No sound at all for this long is a stream that has died. PortAudio
    # delivers silence as zeros, not as nothing, so a working stream is never
    # quiet this long.
    STALLED_S = 3
    # How often a change of the system's default microphone is looked for.
    DEVICE_CHECK_S = 1.0

    def __init__(self, utterances, on_started, on_heard, on_lost,
                 on_moved=None):
        self._utterances = utterances
        self._on_started = on_started
        self._on_heard = on_heard
        self._on_lost = on_lost
        self._on_moved = on_moved
        self._blocks = None
        self._stream = None
        self._thread = None
        self._stopping = False
        self._lock = threading.Lock()

    def start(self):
        """Raises RecorderError if the microphone cannot be opened. Opens
        nothing once `stop` has been called."""
        self._blocks = queue.Queue()
        # Opening takes a moment. Held across it so a `stop` in that moment
        # waits and closes the stream, rather than finding no stream and
        # leaving one open with nobody reading it; and across the thread's
        # start, so `stop` never joins a thread not yet started.
        with self._lock:
            if self._stopping:
                return
            self._stream = _open_input(self._on_audio, movable=True,
                                       on_moved=self._on_moved)
            self._thread = threading.Thread(target=self._run,
                                            name="voice-open-mic", daemon=True)
            self._thread.start()

    def stop(self):
        """Close the microphone. Safe to call more than once, and from the
        callbacks' own thread. True once nothing more will be fed to the
        utterances, so they can be read; False if the reading thread is still
        running, from a callback that has not returned."""
        with self._lock:
            self._stopping = True
            stream, self._stream = self._stream, None
            thread = self._thread
        if stream is not None:
            stream.close()
        if self._blocks is not None:
            self._blocks.put(None)
        if thread is None:
            return True
        if thread is threading.current_thread():
            return False
        thread.join(timeout=2)
        return not thread.is_alive()

    def _on_audio(self, indata, _frames, _time, _status):
        # PortAudio's thread: copy and hand over, nothing more.
        self._blocks.put(indata[:, 0].copy())

    def _run(self):
        wait = min(self.STALLED_S, self.DEVICE_CHECK_S)
        last_block = checked = time.monotonic()
        while True:
            try:
                block = self._blocks.get(timeout=wait)
            except queue.Empty:
                block = _NOTHING
            if block is None or self._stopping:
                return
            now = time.monotonic()
            if now - checked >= self.DEVICE_CHECK_S:
                checked = now
                if audio_streams.refresh():
                    last_block = now
            if block is _NOTHING:
                if now - last_block < self.STALLED_S:
                    continue
                # A device that has just gone may not have handed over the
                # default yet.
                if audio_streams.refresh():
                    last_block = checked = now
                    continue
                log("open microphone delivered nothing for "
                    f"{self.STALLED_S}s", name="voice")
                self._on_lost("The microphone stopped sending sound.")
                return
            last_block = now
            try:
                for event, samples in self._utterances.feed(block):
                    if self._stopping:
                        return
                    if event == cut.STARTED:
                        self._on_started()
                    else:
                        self._on_heard(samples)
            except Exception:
                # One bad block costs that block, not the lock.
                log("open microphone: " + traceback.format_exc(), name="voice")
