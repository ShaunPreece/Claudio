"""Every PortAudio stream in this process, the microphone's and the natural
voice's, and the one place PortAudio's list of devices is refreshed.

PORTAUDIO READS THE SYSTEM'S DEVICES ONCE, as it starts: a headset connected
later is missing from its list, and its default stays whatever was the
default then. Only terminating and initialising it again reads them afresh,
which sounddevice offers as `_terminate` and `_initialize`. That takes about
2 ms, but breaks every stream open at the time. So:

  - The system's defaults (`sound_devices.defaults`) are remembered each time
    PortAudio reads its list, and it is refreshed only once they differ.
  - That is checked as a stream opens, as the natural voice starts each clip
    (`kokoro.Player`), and every second the listen lock's microphone is open
    (`recorder.OpenMic`). Reading the defaults takes under a millisecond.
  - A stream opened as movable is closed for the refresh and opened again
    straight after it, on the new default, with a gap of a few milliseconds.
    A push-to-talk recording is not movable, since the move would cut the
    user's words, so while one is open the refresh waits for a later check.
  - STREAMS ARE MOVED ONLY ONCE THE NEW DEFAULTS HAVE HELD FOR `SETTLE_S`.
    Stopping a stream while macOS is still switching devices can deadlock
    inside PortAudio and Core Audio: PortAudio's stop holds its audio unit's
    lock while it waits for the IO thread, and the IO thread's start-stop
    listener waits for that lock. It happens as AirPods reconnect while the
    cue player's AVAudioEngine rebinds to them.
  - A stop that still hangs is abandoned after `STOP_TIMEOUT_S`: its stream
    is given up, the others reopen on the list PortAudio already has, and no
    refresh is tried again in this process, as PortAudio may be wedged. The
    owner of the lost stream sees a dead device, and the listen lock ends
    saying the microphone stopped, rather than the process freezing.
  - A PORTAUDIO THAT WILL NOT START AGAIN IS TRIED AGAIN at the next check.
    Until then the streams that were to move are silent, which their owners
    see as a dead device, and opening one raises.

Lock order: the module's lock, then a stream's own lock. A stream's lock is
held only around one call into PortAudio.
"""

import threading
import time

import sound_devices
from applog import log


# Picked: longer than macOS takes to hand the defaults to a headset that has
# just connected, and short enough that the lock moves before its microphone
# counts as stalled (`OpenMic.STALLED_S`).
SETTLE_S = 1.5
STOP_TIMEOUT_S = 2.0

_lock = threading.RLock()
_open = []
# The defaults PortAudio's list was read with; None while it has no list,
# before it starts and after a restart that failed.
_seen = None
_started = False
# New defaults waiting to settle, and when they were first seen.
_pending = None
_pending_since = 0.0
# A stop hung: PortAudio is not refreshed again in this process.
_stuck = False


def _defaults():
    try:
        return sound_devices.defaults()
    except Exception as exc:  # noqa: BLE001 - an unreadable default only means no refresh
        log(f"sound devices: defaults not read: {exc!r}", name="voice")
        return None


def _portaudio():
    """sounddevice, which starts PortAudio when first imported. The defaults
    are read at that moment, as it is the moment PortAudio read them."""
    global _seen, _started
    import sounddevice

    if not _started:
        _started = True
        _seen = _defaults()
    return sounddevice


def refresh():
    """Read PortAudio's devices afresh if the system's defaults have changed
    since it last did, moving every movable stream onto them. False when
    nothing changed, when the change has not settled, when a stream that
    cannot move is open, when PortAudio would not restart, or once a stop has
    hung."""
    moved = []
    with _lock:
        global _seen, _pending, _pending_since, _stuck
        # Not started: its first stream reads the devices as they are then.
        if not _started or _stuck:
            return False
        sd = _portaudio()
        now = _defaults()
        if now is None or now == _seen:
            _pending = None
            return False
        if any(not stream.movable for stream in _open):
            return False
        streams = list(_open)
        if streams:
            if now != _pending:
                _pending, _pending_since = now, time.monotonic()
            if time.monotonic() - _pending_since < SETTLE_S:
                return False
        hung = [stream for stream in streams if not stream.suspend()]
        if hung:
            _stuck = True
            log(f"sound devices: {len(hung)} stream(s) did not stop in "
                f"{STOP_TIMEOUT_S:g}s; abandoned, and PortAudio is not "
                "refreshed again", name="voice")
            for stream in hung:
                stream.abandon()
            for stream in streams:
                if stream not in hung:
                    stream.resume(sd)
            return False
        try:
            _restart(sd)
        except Exception as exc:  # noqa: BLE001 - logged, and tried again at the next check
            _seen = None
            log(f"sound devices: PortAudio did not restart: {exc!r}",
                name="voice")
            return False
        _pending = None
        log(f"sound devices: PortAudio refreshed for input "
            f"{_name(now[0])!r}, output {_name(now[1])!r}", name="voice")
        before, _seen = _seen, now
        for stream in streams:
            if stream.resume(sd):
                moved.append(stream)
    # Outside the lock: a listener may say something, which may open a
    # stream of its own.
    if before is None or before[0] != now[0]:
        for stream in moved:
            if stream.on_moved is not None and now[0] is not None:
                stream.on_moved(_name(now[0]))
    return True


def _restart(sd):
    # Already terminated after a restart that failed to initialize, and
    # terminating it twice raises.
    if sd._initialized:
        sd._terminate()
    sd._initialize()


def _name(device):
    return device[1] if device else "none"


class _Stream:
    """One open stream. `make(sd)` returns it unstarted."""

    def __init__(self, make, movable, on_moved):
        self._make = make
        self.movable = movable
        self.on_moved = on_moved
        self._stream = None
        self._closed = False
        self._lock = threading.Lock()

    def _open(self, sd):
        stream = self._make(sd)
        try:
            stream.start()
        except Exception:
            _close(stream, sd)
            raise
        return stream

    def suspend(self):
        """Stop and close it for a move. False if the stop hung."""
        with self._lock:
            stream, self._stream = self._stream, None
        return stream is None or _stopped_in_time(stream)

    def abandon(self):
        """Given up after a hung stop: closed, and out of the open list."""
        with self._lock:
            self._closed = True
        if self in _open:
            _open.remove(self)

    def resume(self, sd):
        """Open on PortAudio's new list. A device that will not open now
        leaves the stream silent, which its owner sees as a dead device."""
        with self._lock:
            if self._closed:
                return False
            try:
                self._stream = self._open(sd)
            except Exception as exc:  # noqa: BLE001 - logged; the owner sees a dead device
                log(f"sound devices: a stream did not reopen: {exc!r}",
                    name="voice")
                return False
        return True

    def write(self, block):
        """Output only. A stream mid-move waits for the move, which happens
        whole under the module's lock, then writes to the new device."""
        with self._lock:
            stream = self._stream
            if stream is not None:
                stream.write(block)
                return
        with _lock:
            pass
        with self._lock:
            if self._stream is None:
                raise OSError("the sound device did not reopen")
            self._stream.write(block)

    def flush(self):
        """Output only: drop what is queued. Nothing to do, since PortAudio
        takes a blocking write only once its buffer has room for it, so
        nothing waits beyond the device's own buffer (`sound_output`)."""

    def close(self):
        with _lock:
            if self in _open:
                _open.remove(self)
            with self._lock:
                self._closed = True
                stream, self._stream = self._stream, None
        if stream is not None:
            _close(stream, _portaudio())


def _stopped_in_time(stream):
    """Abort and close `stream` on a thread of its own, waiting at most
    STOP_TIMEOUT_S. Aborted rather than stopped: a move does not need the
    queued sound played out first."""
    done = threading.Event()

    def stop():
        try:
            stream.abort()
            stream.close()
        except Exception:  # noqa: BLE001 - a device that has gone refuses; the stream is dropped either way
            pass
        finally:
            done.set()

    threading.Thread(target=stop, name="audio-stop", daemon=True).start()
    return done.wait(STOP_TIMEOUT_S)


def _close(stream, sd):
    # A device that has gone can refuse to stop or close. The stream is
    # dropped either way.
    try:
        stream.stop()
        stream.close()
    except sd.PortAudioError:
        pass


def _start(make, movable, on_moved):
    with _lock:
        sd = _portaudio()
        refresh()
        stream = _Stream(make, movable, on_moved)
        stream._stream = stream._open(sd)
        _open.append(stream)
    return stream


def open_input(callback, samplerate, movable=False, on_moved=None,
               **kwargs):
    """A started input stream from the default device, with `close`.
    `on_moved(name)`, for a movable one, after it has moved to another
    default microphone. Raises what PortAudio raises."""
    return _start(lambda sd: sd.InputStream(
        samplerate=samplerate, callback=callback, **kwargs),
        movable, on_moved)


def open_output(samplerate, **kwargs):
    """A started, movable output stream to the default device, with `write`
    and `close`. Raises what PortAudio raises."""
    return _start(lambda sd: sd.OutputStream(samplerate=samplerate, **kwargs),
                  True, None)
