"""Windows' output for the natural voice (`sound_output`): a PortAudio stream
(`voice.audio_streams`), which follows the default device as it changes."""

from voice import audio_streams


# The device's buffer. It must hold more than one of the Player's 50 ms
# blocks: shorter, every block underflows while the next sentence is
# synthesised, heard as a voice through a blown speaker. "low" is long
# enough and has never been heard to crackle.
LATENCY = "low"


def open_stream(samplerate):
    return audio_streams.open_output(samplerate, channels=2,
                                     dtype="float32", latency=LATENCY)
