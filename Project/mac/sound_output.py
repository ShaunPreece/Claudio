"""macOS's output for the natural voice (`sound_output`): an AVAudioEngine of
its own, as the cue player has (`mac.sounds`).

NOT PORTAUDIO. PortAudio probes the input devices as it starts, which macOS
counts as using the microphone, so playing the voice through it brings up
the microphone prompt for an app that has recorded nothing. An engine that
never touches its input node needs no permission.

A block is queued on the player node, at most `AHEAD` at a time, so `write`
blocks at the speed of playback, as a PortAudio stream's does. A buffer's
completion handler runs on an AVFoundation thread when it has played, and
also, at once, for every buffer dropped by `flush`.

An engine stops when the output device changes, and is not restarted: the
next write raises, the player drops the stream, and its next clip opens a new
engine on the new default.
"""

import threading

import numpy as np
from AVFoundation import (
    AVAudioEngine,
    AVAudioFormat,
    AVAudioPCMBuffer,
    AVAudioPlayerNode,
)


# Blocks queued ahead of what is playing: enough that the next sentence's
# synthesis never leaves a gap, few enough that a stop is heard at once.
AHEAD = 3
# How long a write waits for room before checking the engine is still up.
_RECHECK_S = 1.0


class _EngineStream:
    def __init__(self, samplerate, channels=2):
        self._channels = channels
        self._format = AVAudioFormat.alloc(
        ).initStandardFormatWithSampleRate_channels_(samplerate, channels)
        self._engine = AVAudioEngine.alloc().init()
        self._player = AVAudioPlayerNode.alloc().init()
        self._engine.attachNode_(self._player)
        # The main mixer converts to the device's rate inside the engine.
        self._engine.connect_to_format_(self._player,
                                        self._engine.mainMixerNode(),
                                        self._format)
        ok, error = self._engine.startAndReturnError_(None)
        if not ok:
            raise OSError(f"the voice's audio engine did not start: {error}")
        self._player.play()
        self._queued = 0
        self._room = threading.Condition()

    def _played(self):
        with self._room:
            self._queued -= 1
            self._room.notify_all()

    def write(self, block):
        frames = len(block)
        buffer = AVAudioPCMBuffer.alloc().initWithPCMFormat_frameCapacity_(
            self._format, frames)
        buffer.setFrameLength_(frames)
        for channel, data in enumerate(buffer.floatChannelData()
                                       [:self._channels]):
            np.frombuffer(data.as_buffer(frames), dtype=np.float32)[:] = (
                block[:, channel])
        with self._room:
            while self._queued >= AHEAD:
                if (not self._room.wait(_RECHECK_S)
                        and not self._engine.isRunning()):
                    raise OSError("the output device changed")
            if not self._engine.isRunning():
                raise OSError("the output device changed")
            self._queued += 1
        self._player.scheduleBuffer_completionHandler_(buffer, self._played)

    def flush(self):
        """Drop what is queued, so a stop is heard now rather than after
        it. Each dropped buffer's handler runs, emptying the count."""
        self._player.stop()
        self._player.play()

    def close(self):
        self._player.stop()
        self._engine.stop()


def open_stream(samplerate):
    return _EngineStream(samplerate)
