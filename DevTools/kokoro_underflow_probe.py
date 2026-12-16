"""Whether the natural voice crackles because the sound device runs dry:
speaks a few sentences through Kokoro the way `voice.kokoro.KokoroChannel`
does (the next sentence synthesised while this one plays) and counts the
blocks the stream reports as underflowed, once per output latency given.

Plays sound aloud. Run: .venv/bin/python DevTools/kokoro_underflow_probe.py
[latency ...], each "low", "high" or seconds. Default: low high.
"""

import os
import queue
import sys
import threading
import time


sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "Project"))

import numpy as np
import sounddevice

from voice import kokoro


SENTENCES = (
    "This is the first sentence of the natural voice test.",
    "While it plays, the next sentence is being made, as it is in the app.",
    "Listen for crackling, scratching or clicks between the words.",
    "This is the last sentence of this run.",
)


def _latency(text):
    try:
        return float(text)
    except ValueError:
        return text


def run(engine, latency):
    voice = kokoro.voice_from_setting(None)
    clips = queue.Queue()

    def make():
        for sentence in SENTENCES:
            samples, _rate = engine.create(
                f"Latency {latency}. {sentence}" if sentence is SENTENCES[0]
                else sentence, voice=voice, speed=1.0,
                lang=kokoro.lang_for(voice))
            mono = kokoro.normalised(samples).reshape(-1, 1)
            clips.put(np.repeat(mono, 2, axis=1))
        clips.put(None)

    threading.Thread(target=make, daemon=True).start()
    stream = sounddevice.OutputStream(samplerate=kokoro.SAMPLE_RATE,
                                      channels=2, dtype="float32",
                                      latency=latency)
    stream.start()
    blocks = underflows = 0
    try:
        while (clip := clips.get()) is not None:
            for start in range(0, len(clip), kokoro.Player.BLOCK):
                blocks += 1
                if stream.write(clip[start:start + kokoro.Player.BLOCK]):
                    underflows += 1
        time.sleep(stream.latency + 0.2)
        print(f"latency {latency} ({stream.latency * 1000:.0f} ms): "
              f"{underflows} of {blocks} blocks underflowed", flush=True)
    finally:
        stream.close()


def main():
    latencies = [_latency(a) for a in sys.argv[1:]] or ["low", "high"]
    print(f"Output device: {sounddevice.query_devices(kind='output')['name']}")
    engine = kokoro._load_kokoro()
    for latency in latencies:
        run(engine, latency)
        time.sleep(1.0)


if __name__ == "__main__":
    main()
