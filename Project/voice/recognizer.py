"""Speech to text with a local Whisper model (faster-whisper on the CPU).

`Recognizer.transcribe` takes one recording, from push to talk or one utterance
of the listen lock, and returns text, or returns nothing and says why. Whisper
answers with text whatever it is given: on silence or a cough it invents a
plausible sentence rather than reporting nothing, and an invented prompt is
worse than a missed one, because Claude then answers something the user never
said. `judge` is where that is caught.

Synchronous on purpose. A transcription is a second or so of solid CPU and must
not run on the UI thread or the audio callback, but which thread it does run on
is the caller's decision.

THE CPU, NOT A GRAPHICS CARD. A card helps NVIDIA owners only, and its gain
(`small.en` at card speed) costs a 553 MB cuBLAS download for accuracy nobody
has needed, while `base.en` on the CPU answers in under a second (the timings
are in `models.py`).
"""

import re
import time
from dataclasses import dataclass, field

import numpy as np

from .models import DEFAULT_MODEL, model_path


# Whisper requires 16 kHz mono; the recorder captures at exactly this rate so
# no resampling step exists.
SAMPLE_RATE = 16000


@dataclass
class Segment:
    """One of Whisper's segments, with the numbers the keep-or-drop decision
    uses. Kept for dropped segments too: the rejected ones are what any
    re-tuning of the thresholds is judged against."""
    text: str
    no_speech_prob: float
    avg_logprob: float
    compression_ratio: float
    dropped: str | None = None


@dataclass
class Transcript:
    """What was said, or why nothing usable came back. Empty `text` with
    `rejected` set is a normal outcome: cue the user and send nothing."""
    text: str
    audio_ms: int
    transcribe_ms: int
    segments: list = field(default_factory=list)
    rejected: str | None = None


# Thresholds. Whisper's own reject rule needs BOTH high no-speech and low
# confidence, and it leaks: boilerplate hallucinated onto silence is confident
# precisely because it is boilerplate.
MAX_NO_SPEECH_PROB = 0.6
MIN_AVG_LOGPROB = -1.0
# Text that compresses this well is a repetition loop, Whisper's other failure
# on noise.
MAX_COMPRESSION_RATIO = 2.4
# Overwhelming no-speech evidence rejects on its own. Measured on small.en:
# digital silence, hiss and a 300 Hz hum all return "you" at 0.86 to 0.88
# no-speech with a log probability of only -0.7, which the paired rule passes.
# Real speech peaked at 0.445 over 24 segments, and one-word answers padded with
# a second of room tone scored 0.03 or below.
CERTAIN_NO_SPEECH_PROB = 0.7


class Recognizer:
    """Loads the model once and warms it, then transcribes recordings."""

    def __init__(self, model=DEFAULT_MODEL, hotwords=""):
        from faster_whisper import WhisperModel

        # Proper nouns Whisper would otherwise mishear ("Claudio", project
        # names). Whisper's own hint mechanism, applied every call.
        self.hotwords = hotwords
        self._model = WhisperModel(
            model_path(model),
            device="cpu",
            compute_type="int8",
            # Never reaches the network: a missing model is an error the caller
            # reports, not a silent multi-hundred-megabyte download.
            local_files_only=True,
        )
        # CTranslate2's first run is far slower than the rest; paying it here
        # keeps it off the user's first question. Half a second of silence does
        # full-size work, since every input is padded to 30 seconds.
        started = time.perf_counter()
        self._run(np.zeros(SAMPLE_RATE // 2, dtype=np.float32))
        self.warmup_s = time.perf_counter() - started

    def transcribe(self, audio, more_hotwords=""):
        """`more_hotwords`: names to listen for in this recording only, such
        as the open projects the listen lock can be switched to."""
        audio = np.asarray(audio, dtype=np.float32)
        audio_ms = int(len(audio) * 1000 / SAMPLE_RATE)
        started = time.perf_counter()
        raw = self._run(audio, more_hotwords)
        transcribe_ms = int((time.perf_counter() - started) * 1000)

        segments, kept = [], []
        for item in raw:
            seg = Segment(
                text=item.text.strip(),
                no_speech_prob=float(item.no_speech_prob),
                avg_logprob=float(item.avg_logprob),
                compression_ratio=float(item.compression_ratio),
            )
            seg.dropped = judge(seg)
            segments.append(seg)
            if seg.dropped is None:
                kept.append(seg.text)

        text = " ".join(kept).strip()
        rejected = None
        if text and only_hints(text, f"{self.hotwords}, {more_hotwords}"):
            # Given a cough, Whisper can answer with its hint list read back
            # ("Claudio, NVDA, ClaudeSandbox"), confidently enough to pass
            # `judge`.
            text, rejected = "", "only the hint words"
        elif not text:
            reasons = sorted({s.dropped for s in segments if s.dropped})
            rejected = "; ".join(reasons) if reasons else "nothing recognised"
        return Transcript(text, audio_ms, transcribe_ms, segments, rejected)

    def _run(self, audio, more_hotwords=""):
        # faster-whisper returns a generator and does the work on iteration:
        # nothing happens until the list is built, so timing the call alone
        # reports microseconds.
        segments, _info = self._model.transcribe(
            audio,
            language="en",
            # Beam 1 saves only about 3% with identical text
            # (DevTools/beam_size_check.py): the encoder pads every recording
            # to 30 seconds, so the decoder's share of the time is small.
            beam_size=5,
            # The previous recording's text as a prompt is what sends Whisper
            # into repetition loops, and each recording stands alone.
            condition_on_previous_text=False,
            without_timestamps=True,
            # The speech is already bounded, by the user's two key presses or
            # by the listen lock's cutter. Whisper's own VAD would re-trim it
            # and can clip the first word.
            vad_filter=False,
            # The same numbers as judge(), so Whisper's internal fallback and
            # the post-filter agree on what a bad segment is.
            no_speech_threshold=MAX_NO_SPEECH_PROB,
            log_prob_threshold=MIN_AVG_LOGPROB,
            compression_ratio_threshold=MAX_COMPRESSION_RATIO,
            hotwords=", ".join(w for w in (self.hotwords, more_hotwords)
                               if w) or None,
        )
        return list(segments)


def judge(seg):
    """Why this segment should be dropped, or None to keep it. Phrased for a
    log, since the thresholds are tuned by reading what they rejected."""
    if not seg.text:
        return "empty"
    if seg.compression_ratio > MAX_COMPRESSION_RATIO:
        return f"repetition loop (compression {seg.compression_ratio:.1f})"
    # The rule that does the work: a bare "you" on silence is predicted
    # confidently, so the paired rule below cannot catch it.
    if seg.no_speech_prob >= CERTAIN_NO_SPEECH_PROB:
        return f"silence (no-speech {seg.no_speech_prob:.2f})"
    # Either condition alone rejects real speech: a quiet last word scores
    # badly on log probability, and a clear word in a mostly silent recording
    # scores badly on no-speech.
    if (seg.no_speech_prob > MAX_NO_SPEECH_PROB
            and seg.avg_logprob < MIN_AVG_LOGPROB):
        return (f"unlikely (no-speech {seg.no_speech_prob:.2f}, "
                f"logprob {seg.avg_logprob:.2f})")
    return None


def only_hints(text, hints):
    """Whether every word of `text` is a word of the comma list `hints`. A
    project's name said on its own is no prompt either, so nothing real is
    lost."""
    hint_words = set(_words(hints))
    words = _words(text)
    return bool(words) and all(word in hint_words for word in words)


def _words(text):
    return re.findall(r"[a-z0-9']+", text.lower())
