"""Measure what Whisper's beam size costs and buys.

`recognizer._run` asks for beam_size=5. Five candidate transcripts are kept
alive instead of one, so a word that looks right locally and wrong in context
can still be recovered, and the decoder does about five times the work for it.
This measures both halves.

Speech comes from Kokoro rather than a microphone, so the run is repeatable and
needs nobody present. CLEAN SYNTHETIC SPEECH UNDERSTATES THE ACCURACY GAP: beam
search earns its keep on the recordings greedy decoding gets wrong, and a voice
with no background, no accent and no hesitation gives it little to recover
from. Treat a tie here as "no difference on easy audio", never as "no
difference".

Run: .venv\\Scripts\\python.exe DevTools\\beam_size_check.py
"""

import os
import statistics
import sys
import time


sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "Project"))

import numpy as np

from voice import kokoro
from voice.models import DEFAULT_MODEL, model_path
from voice.recognizer import SAMPLE_RATE, judge


# What somebody actually says to the assistant: proper nouns, numbers, a
# couple of homophone traps, and one long one for the decoding cost.
PHRASES = [
    "what time is it",
    "read me the latest email from Hydra",
    "open the Claudio project and show me the changelog",
    "set a reminder for quarter past four tomorrow afternoon",
    "is their car parked over there or is it ours",
    "summarise the last three messages and tell me which one needs an answer "
    "first, then draft a short reply to it",
]

BEAMS = (1, 5)
RUNS = 3


def synthesise(text):
    """16 kHz mono float32, the rate Whisper wants and the recorder captures."""
    engine = kokoro._load_kokoro()
    samples, rate = engine.create(text, voice="af_heart", speed=1.0,
                                  lang="en-us")
    samples = np.asarray(samples, dtype=np.float32)
    # Kokoro is 24 kHz. Linear resampling is enough: Whisper's own front end
    # is a mel filterbank, far coarser than any artefact this introduces.
    want = int(len(samples) * SAMPLE_RATE / rate)
    return np.interp(np.linspace(0, len(samples) - 1, want),
                     np.arange(len(samples)), samples).astype(np.float32)


def transcribe(model, audio, beam):
    segments, _info = model.transcribe(
        audio, language="en", beam_size=beam,
        condition_on_previous_text=False, without_timestamps=True,
        vad_filter=False, no_speech_threshold=0.6, log_prob_threshold=-1.0,
        compression_ratio_threshold=2.4,
    )
    kept = [s.text.strip() for s in segments
            if judge(type("S", (), {"text": s.text.strip(),
                                    "no_speech_prob": s.no_speech_prob,
                                    "avg_logprob": s.avg_logprob,
                                    "compression_ratio": s.compression_ratio})
                     ) is None]
    return " ".join(kept).strip()


def normalise(text):
    return "".join(c for c in text.lower() if c.isalnum() or c == " ").split()


def main():
    from faster_whisper import WhisperModel

    name = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_MODEL
    print(f"model {name}, {RUNS} runs per phrase per beam size\n")
    model = WhisperModel(model_path(name), device="cpu", compute_type="int8",
                         local_files_only=True)
    # CTranslate2's first run is far slower than the rest.
    transcribe(model, np.zeros(SAMPLE_RATE // 2, dtype=np.float32), 1)

    totals = {beam: [] for beam in BEAMS}
    wrong = {beam: 0 for beam in BEAMS}
    for phrase in PHRASES:
        audio = synthesise(phrase)
        print(f'"{phrase}"  ({len(audio) / SAMPLE_RATE:.1f} s)')
        for beam in BEAMS:
            times, heard = [], ""
            for _ in range(RUNS):
                started = time.perf_counter()
                heard = transcribe(model, audio, beam)
                times.append(time.perf_counter() - started)
            best = min(times)
            totals[beam].append(best)
            match = normalise(heard) == normalise(phrase)
            if not match:
                wrong[beam] += 1
            print(f"   beam {beam}: {best * 1000:4.0f} ms  "
                  f"{'exact' if match else 'DIFFERENT: ' + heard!s}")
        print()

    print("Totals, best of each phrase:")
    for beam in BEAMS:
        print(f"  beam {beam}: median {statistics.median(totals[beam]) * 1000:4.0f} ms, "
              f"slowest {max(totals[beam]) * 1000:4.0f} ms, "
              f"{wrong[beam]} of {len(PHRASES)} phrases not word perfect")


if __name__ == "__main__":
    main()
