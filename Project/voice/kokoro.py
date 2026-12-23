"""The Voice Assistant's natural voice: Kokoro, a small neural voice (82 million
parameters, Apache 2.0) run on the CPU through kokoro-onnx.

Nothing heavy is imported until something is spoken, so settings can list the
voices without loading numpy and onnxruntime into every window.

MEASURED ON A LEGION CPU: the full-precision model synthesises at 0.36 to 0.43
of real time, so the next sentence is ready before the current one ends. The
int8 model, a quarter of the download, runs at 1.1 to 1.6 and cannot keep up.
Loaded, the model holds about 400 MB of memory, all of it returned when it is
dropped, so it is loaded when wanted and dropped after a quiet spell
(`UNLOAD_AFTER_S`) rather than held for the life of the background Claudio.

THE SOUND DEVICE IS OPEN ONLY WHILE THERE IS AUDIO (`Player`). An open output
stream counts as media playing, and Windows will not sleep while one is open.
"""

import contextlib
import hashlib
import os
import queue
import threading
import urllib.request

import numpy as np

import sound_output
import tls
from applog import log

from . import audio_streams, models


# Stored as the assistant's voice setting, so a system voice name and a
# Kokoro voice never collide.
PREFIX = "kokoro:"
# The setting for the system's default voice, on a Mac as on Windows. No
# setting at all means the natural default below.
WINDOWS_DEFAULT = "windows"
# The setting for speaking through the user's own screen reader. Not a voice
# name SAPI could ever report: those name a vendor and a language.
SCREEN_READER = "screen reader"

# (id, spoken label). Every English voice in voices-v1.0.bin: Kokoro's others
# need their own phonemisers. Ids are language then gender, so bf_ is British
# female. Within each group, the voices that sound best come first.
VOICES = (
    ("af_heart", "Heart, American female"),
    ("af_bella", "Bella, American female"),
    ("af_nicole", "Nicole, American female, soft"),
    ("af_sarah", "Sarah, American female"),
    ("af_aoede", "Aoede, American female"),
    ("af_kore", "Kore, American female"),
    ("af_nova", "Nova, American female"),
    ("af_alloy", "Alloy, American female"),
    ("af_sky", "Sky, American female"),
    ("af_jessica", "Jessica, American female"),
    ("af_river", "River, American female"),
    ("am_michael", "Michael, American male"),
    ("am_fenrir", "Fenrir, American male"),
    ("am_puck", "Puck, American male"),
    ("am_adam", "Adam, American male"),
    ("am_echo", "Echo, American male"),
    ("am_eric", "Eric, American male"),
    ("am_liam", "Liam, American male"),
    ("am_onyx", "Onyx, American male"),
    ("am_santa", "Santa, American male"),
    ("bf_emma", "Emma, British female"),
    ("bf_isabella", "Isabella, British female"),
    ("bf_alice", "Alice, British female"),
    ("bf_lily", "Lily, British female"),
    ("bm_george", "George, British male"),
    ("bm_fable", "Fable, British male"),
    ("bm_lewis", "Lewis, British male"),
    ("bm_daniel", "Daniel, British male"),
)
DEFAULT_VOICE = "af_heart"

SAMPLE_RATE = 24000

_RELEASE = ("https://github.com/thewh1teagle/kokoro-onnx/releases/download/"
            "model-files-v1.0/")
# name: (sha256, bytes). Checked after download, so a truncated or replaced
# file is never loaded.
FILES = {
    "kokoro-v1.0.onnx": (
        "7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5",
        325532387),
    "voices-v1.0.bin": (
        "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d",
        28214398),
}
DOWNLOAD_MB = 350

UNLOAD_AFTER_S = 600


def voice_from_setting(value):
    """The Kokoro voice id a voice setting names, or None for a system
    voice."""
    if value is None:
        return DEFAULT_VOICE
    if isinstance(value, str) and value.startswith(PREFIX):
        voice = value[len(PREFIX):]
        return voice if voice in dict(VOICES) else DEFAULT_VOICE
    return None


def setting_for(voice):
    return PREFIX + voice


def speed_for(rate):
    """Kokoro's speed for the -10 to 10 rate shared with the system voice:
    half speed to double, normal at 0."""
    return 2 ** (max(-10, min(10, rate or 0)) / 10)


def lang_for(voice):
    # The wrong one still speaks, with the other accent's pronunciations.
    return "en-gb" if voice.startswith(("bf_", "bm_")) else "en-us"


# ---- the model files -----------------------------------------------------

def folder():
    path = os.path.join(models.models_dir(), "kokoro")
    os.makedirs(path, exist_ok=True)
    return path


def is_downloaded():
    return not _missing()


class Cancelled(Exception):
    """`download` was told to stop. Nothing is left half-written."""


def _missing():
    """{file name: (sha256, bytes)} for the files not yet on disk."""
    here = folder()
    return {name: entry for name, entry in FILES.items()
            if not _complete(os.path.join(here, name), entry[1])}


def _complete(path, size):
    return os.path.isfile(path) and os.path.getsize(path) == size


def bytes_to_download():
    return sum(size for _sha, size in _missing().values())


def download(progress=None, cancelled=None):
    """Fetch whichever files are missing. Raises OSError on failure and
    Cancelled when `cancelled()` turns true, either way leaving nothing
    half-written under the real name. `progress(received)` is called after
    each block with the bytes received so far, out of `bytes_to_download()`
    as it was before the call."""
    received = 0
    for name, (sha, _size) in _missing().items():
        path = os.path.join(folder(), name)
        # Named for this process: App settings and the background Claudio
        # can download at the same time, and sharing one partial file would
        # interleave their writes.
        part = f"{path}.{os.getpid()}.part"
        digest = hashlib.sha256()
        try:
            with urllib.request.urlopen(_RELEASE + name, timeout=60,
                                        context=tls.context()) as response, \
                    open(part, "wb") as out:
                while True:
                    if cancelled is not None and cancelled():
                        raise Cancelled()
                    block = response.read(1 << 20)
                    if not block:
                        break
                    digest.update(block)
                    out.write(block)
                    received += len(block)
                    if progress is not None:
                        progress(received)
        except BaseException:
            _remove_quietly(part)
            raise
        if digest.hexdigest() != sha:
            _remove_quietly(part)
            raise OSError(f"{name} did not download correctly")
        os.replace(part, path)


def has_files():
    """Any of the natural voice on disk, a partial download included."""
    return any(name in FILES or name.endswith(".part")
               for name in os.listdir(folder()))


def remove():
    """Delete the downloaded files, partial ones included. Raises OSError
    once every file has been tried, if one would not go.

    A loaded Kokoro holds voices-v1.0.bin open, while the .onnx, read whole,
    can be deleted under it (measured with kokoro-onnx 0.5.0). So on Windows
    a process that has spoken in the natural voice within `UNLOAD_AFTER_S`
    keeps that one file. What did go stays gone, and choosing a natural
    voice again fetches only what is missing."""
    here = folder()
    failed = None
    for name in os.listdir(here):
        if name in FILES or name.endswith(".part"):
            try:
                os.remove(os.path.join(here, name))
            except OSError as exc:
                failed = exc
    if failed is not None:
        raise failed


def _remove_quietly(path):
    with contextlib.suppress(OSError):
        os.remove(path)


# ---- playback ------------------------------------------------------------

class Player:
    """Plays clips one after another on a thread of its own, writing in
    short blocks so `stop` cuts in within one. The stream is opened for the
    first clip and closed once nothing has been queued for `CLOSE_AFTER_S`.

    A device that fails mid-clip (headphones switched off, a headset
    unplugged) costs that clip only: the stream is dropped and the next clip
    opens the default device afresh. A device that cannot be opened at all
    sets `failed`, so the channel hands over to the system voice."""

    BLOCK = SAMPLE_RATE // 20       # 50 ms
    CLOSE_AFTER_S = 15

    def __init__(self, open_stream=None):
        # `open_stream()` returns a started stream with write() and close();
        # replaced in tests.
        self._open_stream = open_stream or _open_output
        self._queue = queue.Queue()
        # Bumped by stop(). A clip carries the generation it was queued in.
        self.generation = 0
        self.failed = False
        # Clips queued or being written, counted rather than read off the
        # queue: the one being written has already left it.
        self._clips = 0
        self._clips_lock = threading.Lock()
        self._thread = threading.Thread(target=self._run, name="voice-player",
                                        daemon=True)
        self._thread.start()

    @property
    def busy(self):
        """A clip is playing or waiting to."""
        return self._clips > 0

    def play(self, samples, generation):
        if generation == self.generation:
            with self._clips_lock:
                self._clips += 1
            self._queue.put((generation, samples))

    def stop(self):
        """Silence at once. Safe from any thread."""
        self.generation += 1

    def close(self):
        self.stop()
        self._queue.put(None)

    def _run(self):
        stream = None
        try:
            while True:
                try:
                    item = self._queue.get(
                        timeout=self.CLOSE_AFTER_S if stream else None)
                except queue.Empty:
                    _close_quietly(stream)
                    stream = None
                    continue
                if item is None:
                    return
                try:
                    stream = self._play(stream, *item)
                finally:
                    with self._clips_lock:
                        self._clips -= 1
        finally:
            _close_quietly(stream)

    def _play(self, stream, generation, samples):
        """Write one clip. Returns the stream to keep, None once dropped."""
        if generation != self.generation:
            return stream
        # A new default device since the last clip moves the open stream
        # (`audio_streams`).
        audio_streams.refresh()
        if stream is None:
            try:
                stream = self._open_stream()
            except Exception as exc:
                log(f"no sound device for the natural voice: {exc!r}",
                    name="voice")
                self.failed = True
                # Discards the clips already queued behind this one.
                self.stop()
                return None
        try:
            for start in range(0, len(samples), self.BLOCK):
                if generation != self.generation:
                    # Stopped: what is already queued goes too.
                    stream.flush()
                    break
                stream.write(samples[start:start + self.BLOCK])
        except Exception as exc:
            log(f"voice playback failed: {exc!r}", name="voice")
            _close_quietly(stream)
            return None
        return stream


def _close_quietly(stream):
    # Closing a stream whose device has gone can raise too. The stream is
    # dropped either way.
    if stream is None:
        return
    try:
        stream.close()
    except Exception as exc:
        log(f"closing the sound device: {exc!r}", name="voice")


def _open_output():
    # Two channels, the clip in both: on a Mac a one-channel stream plays
    # from the left speaker alone, heard as a voice far quieter than the
    # rest of the system.
    return sound_output.open_stream(SAMPLE_RATE)


# The level each sentence is raised to, and the most it may be raised by.
# The model's output peaks well below full scale, so played as it comes the
# voice is quieter than the screen reader beside it. A near-silent clip is
# not raised to a roar.
PEAK = 0.9
_MAX_GAIN = 4.0


def normalised(samples):
    """`samples` as float32, scaled so the loudest is at PEAK, never
    lowered."""
    samples = np.asarray(samples, dtype="float32")
    peak = float(np.max(np.abs(samples))) if samples.size else 0.0
    if peak <= 0.0:
        return samples
    gain = min(PEAK / peak, _MAX_GAIN)
    return samples * gain if gain > 1.0 else samples


# ---- the channel ---------------------------------------------------------

class KokoroUnavailable(RuntimeError):
    """The model could not be loaded or the sound device opened; the system
    voice takes over."""


class KokoroChannel:
    """A speech channel (see `voice.channels`) that returns as soon
    as a sentence is QUEUED, not spoken, so the next one is synthesised while
    this one plays."""

    name = "Kokoro"
    blocks_until_spoken = False

    def __init__(self, voice, rate=0, load=None, player=None):
        """`load()` returns an object with Kokoro's create(); replaced in
        tests, as is `player`."""
        self.voice = voice
        self.speed = speed_for(rate)
        self._load = load or _load_kokoro
        self._player = player or Player()
        self._engine = None
        self._lock = threading.Lock()
        self._unload_timer = None

    def available(self):
        return is_downloaded()

    def prepare(self):
        """Load the model in the background, ahead of the first sentence. A
        load nothing is spoken after is dropped after `UNLOAD_AFTER_S`."""
        threading.Thread(target=self._load_ahead, name="voice-kokoro-load",
                         daemon=True).start()

    def _load_ahead(self):
        try:
            self._loaded()
        except KokoroUnavailable:
            # Already logged. `speak` meets it again and hands over to the
            # system voice.
            return
        self._keep_loaded()

    def speak(self, text, interrupt=False, poll=None, volume=1.0):
        """False if `poll` or a silence cut it short. Raises KokoroUnavailable
        if the model cannot be loaded or the sound device cannot be opened.
        `volume`: a share of the normal level, for a line meant to sit under
        everything else."""
        if self._player.failed:
            raise KokoroUnavailable("no sound device")
        if not any(ch.isalnum() for ch in text):
            # Kokoro raises on text that phonemises to nothing.
            return True
        generation = self._player.generation
        engine = self._loaded()
        samples, _rate = engine.create(text, voice=self.voice,
                                       speed=self.speed,
                                       lang=lang_for(self.voice))
        self._keep_loaded()
        # Checked after synthesis too: a long sentence takes long enough for
        # the user to start talking part way through.
        if (poll is not None and poll()) or generation != self._player.generation:
            return False
        if samples is not None and len(samples):
            # The same samples in both columns: the stream is stereo.
            mono = (normalised(samples) * volume).reshape(-1, 1)
            self._player.play(np.repeat(mono, 2, axis=1), generation)
        return True

    @property
    def playing(self):
        """A sentence `speak` has returned from is still being heard."""
        return self._player.busy

    def silence(self):
        self._player.stop()

    def close(self):
        self._player.close()
        with self._lock:
            if self._unload_timer is not None:
                self._unload_timer.cancel()
            self._engine = None

    def _loaded(self):
        with self._lock:
            if self._engine is None:
                try:
                    self._engine = self._load()
                except Exception as exc:
                    log(f"Kokoro failed to load: {exc!r}", name="voice")
                    raise KokoroUnavailable(str(exc)) from exc
                log("Kokoro loaded", name="voice")
            return self._engine

    def _keep_loaded(self):
        with self._lock:
            if self._unload_timer is not None:
                self._unload_timer.cancel()
            self._unload_timer = threading.Timer(UNLOAD_AFTER_S, self._unload)
            self._unload_timer.daemon = True
            self._unload_timer.start()

    def _unload(self):
        with self._lock:
            if self._engine is not None:
                self._engine = None
                log("Kokoro unloaded after a quiet spell", name="voice")


def _load_kokoro():
    from kokoro_onnx import Kokoro

    base = folder()
    return Kokoro(os.path.join(base, "kokoro-v1.0.onnx"),
                  os.path.join(base, "voices-v1.0.bin"))
