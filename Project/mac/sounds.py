"""macOS's cue player (`sounds`): one AVAudioEngine kept running, and the
active app.

A sound player that opens its own output for each cue, as NSSound does, makes
the device start and stop its stream every time, and many USB audio
interfaces pop when a stream stops: a click at the end of every cue. So every
cue plays through one engine whose stream stays open while cues are coming,
and closes only after `_IDLE_SECONDS` without one, to stop holding the device
awake. The first cue after a quiet spell can still click; a run of thinking
cues does not.

A new cue stops the one playing, as winsound's does on Windows, so a burst of
cues never piles up. If the engine cannot start, or cannot read the cue, the
cue plays through NSSound instead, click and all, rather than not at all."""

import threading

from AppKit import NSApplication, NSSound
from AVFoundation import (
    AVAudioEngine,
    AVAudioFile,
    AVAudioPCMBuffer,
    AVAudioPlayerNode,
)
from Foundation import NSURL

from applog import log


# How long the engine keeps the output open after the last cue ends. Longer
# than the gap between thinking cues, so a turn's run of them never closes it.
_IDLE_SECONDS = 30.0

_lock = threading.Lock()
_engine = None
_player = None
_format = None
# Each cue file's decoded audio, by path. The files are never rewritten under
# the same name: a changed cue gets a new name (sounds._cached_wav).
_buffers = {}
_unreadable = set()
# Bumped by every play, so an idle timer that a later cue overtook does nothing.
_generation = 0
_idle_timer = None
_fallback = None


def _load(path):
    """The cue's decoded audio, or None when AVAudioFile cannot read it,
    which is logged once per path."""
    buffer = _buffers.get(path)
    if buffer is not None:
        return buffer
    url = NSURL.fileURLWithPath_(path)
    audio_file, error = AVAudioFile.alloc().initForReading_error_(url, None)
    buffer = None
    if audio_file is not None:
        buffer = AVAudioPCMBuffer.alloc().initWithPCMFormat_frameCapacity_(
            audio_file.processingFormat(), audio_file.length())
        ok, error = audio_file.readIntoBuffer_error_(buffer, None)
        if not ok:
            buffer = None
    if buffer is None:
        if path not in _unreadable:
            _unreadable.add(path)
            log(f"sounds: {path} could not be read, so it plays through "
                f"NSSound: {error}")
        return None
    _buffers[path] = buffer
    return buffer


def _start_engine(audio_format):
    """Build and start a fresh engine for buffers of `audio_format`.

    It is rebuilt rather than restarted: an engine stopped by a change of
    output device keeps connections made for the old device, and rebuilding
    takes a few milliseconds."""
    global _engine, _player, _format
    _stop_engine()
    engine = AVAudioEngine.alloc().init()
    player = AVAudioPlayerNode.alloc().init()
    engine.attachNode_(player)
    # The main mixer converts to the device's rate inside the open stream.
    engine.connect_to_format_(player, engine.mainMixerNode(), audio_format)
    ok, error = engine.startAndReturnError_(None)
    if not ok:
        log(f"sounds: the cue engine did not start, so cues use NSSound: {error}")
        return False
    _engine, _player, _format = engine, player, audio_format
    return True


def _stop_engine():
    global _engine, _player, _format
    if _engine is not None:
        _player.stop()
        _engine.stop()
    _engine = _player = _format = None


def _play_fallback(path):
    global _fallback
    sound = NSSound.alloc().initWithContentsOfFile_byReference_(path, True)
    if sound is None:
        return
    if _fallback is not None:
        _fallback.stop()
    # An NSSound that is released stops, so the one playing stays referenced.
    _fallback = sound
    sound.play()


def _schedule_idle_stop(seconds, generation):
    global _idle_timer
    if _idle_timer is not None:
        _idle_timer.cancel()
    _idle_timer = threading.Timer(seconds, _idle_stop, args=(generation,))
    _idle_timer.daemon = True
    _idle_timer.start()


def _idle_stop(generation):
    with _lock:
        if generation == _generation:
            _stop_engine()


def play_wav(path):
    global _generation
    with _lock:
        buffer = _load(path)
        if buffer is None:
            _play_fallback(path)
            return
        audio_format = buffer.format()
        running = _engine is not None and _engine.isRunning()
        if not (running and _format.isEqual_(audio_format)):
            if not _start_engine(audio_format):
                _play_fallback(path)
                return
        _player.stop()
        _player.scheduleBuffer_atTime_options_completionHandler_(
            buffer, None, 0, None)
        _player.play()
        _generation += 1
        length = buffer.frameLength() / audio_format.sampleRate()
        _schedule_idle_stop(length + _IDLE_SECONDS, _generation)


def in_foreground():
    return bool(NSApplication.sharedApplication().isActive())
