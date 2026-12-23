"""Whether a stretch of audio holds a voice, from Silero VAD.

The model ships inside faster-whisper (`faster_whisper/assets`), so it is on
every PC that has speech recognition and is not a download of its own. It is
a few hundred kilobytes and takes about a millisecond per 32 ms window on the
CPU, cheap enough to ask about every sound an open microphone hears.
"""

import threading


# Silero's own default. Its probabilities are sharply two-sided on speech and
# on knocks, beeps and footsteps alike, so the middle is a safe line.
THRESHOLD = 0.5

# Less speech than this in a stretch is a cough or a click.
MIN_SPEECH_MS = 150

_lock = threading.Lock()


def speech_s(audio, sample_rate=16000):
    """Seconds of speech Silero finds in `audio`, float32 mono."""
    return sum(s["end"] - s["start"]
               for s in _stretches(audio, sample_rate)) / sample_rate


def voice_end(audio, sample_rate=16000):
    """The sample index at which the last speech in `audio` ends, or None if
    Silero finds none."""
    stretches = _stretches(audio, sample_rate)
    return stretches[-1]["end"] if stretches else None


def _stretches(audio, sample_rate):
    from faster_whisper.vad import VadOptions, get_speech_timestamps

    options = VadOptions(threshold=THRESHOLD,
                         min_speech_duration_ms=MIN_SPEECH_MS,
                         min_silence_duration_ms=100, speech_pad_ms=0)
    # One model per process (`get_vad_model` caches it), and an ONNX session
    # is not documented as safe to run from two threads at once.
    with _lock:
        return get_speech_timestamps(audio, options, sample_rate)
