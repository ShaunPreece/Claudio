"""Hands-on check of voice input: the double tap, the microphone and Whisper.

    .venv\\Scripts\\python.exe DevTools\\voice_check.py [--model base.en]

Double tap Control from any app: a rising tone, then speak. Double tap again:
a falling tone, then the recognised text is spoken back in the Windows voice
with how long recognition took. Ends after five recordings or five minutes.
Everything is also written to voice_check.log in Claudio's logs folder.

The model is copied from the Hugging Face cache if another project already
downloaded it, and otherwise downloaded into Claudio's own folder.
"""

import argparse
import glob
import os
import queue
import shutil
import sys
import time
import winsound


sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "Project"))

import paths
from voice import models, recognizer
from voice.recorder import Recorder
from voice.trigger import Trigger
from win.selfdrive.speech import SapiChannel


LOG = os.path.join(paths.logs_dir(), "voice_check.log")


def log(text):
    line = f"{time.strftime('%H:%M:%S')} {text}"
    print(line, flush=True)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")


def ensure_model(name):
    if models.is_downloaded(name):
        return
    cached = glob.glob(os.path.join(
        os.path.expanduser("~"), ".cache", "huggingface", "hub",
        f"models--Systran--faster-whisper-{name}", "snapshots", "*"))
    if cached:
        log(f"copying {name} from the Hugging Face cache")
        shutil.copytree(cached[0], models.model_path(name),
                        dirs_exist_ok=True)
    else:
        log(f"downloading {name}")
        models.download(name)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default=models.DEFAULT_MODEL,
                        choices=models.MODELS)
    args = parser.parse_args()

    voice = SapiChannel()
    ensure_model(args.model)
    rec = recognizer.Recognizer(args.model, hotwords="Claudio Claude NVDA")
    log(f"{args.model} loaded, warm-up {rec.warmup_s:.1f} s")

    presses = queue.Queue()
    trigger = Trigger(lambda: presses.put(time.monotonic()))
    trigger.start()
    voice.speak(f"Voice check ready with {args.model}. Double tap control, "
                "then speak.")

    recorder = Recorder()
    done = 0
    deadline = time.monotonic() + 300
    try:
        while done < 5 and time.monotonic() < deadline:
            try:
                presses.get(timeout=1)
            except queue.Empty:
                continue
            if not recorder.recording:
                voice.silence()
                recorder.start()
                winsound.Beep(660, 60)
                winsound.Beep(880, 60)
                log("recording")
                continue
            audio = recorder.stop()
            winsound.Beep(880, 60)
            winsound.Beep(660, 60)
            result = rec.transcribe(audio)
            done += 1
            log(f"{result.audio_ms} ms of audio, {result.transcribe_ms} ms to "
                f"recognise: {result.text!r} rejected={result.rejected!r}")
            if result.text:
                voice.speak(f"{result.text}. {result.transcribe_ms} "
                            "milliseconds.")
            else:
                voice.speak(f"Nothing recognised: {result.rejected}.")
    finally:
        recorder.stop()
        trigger.stop()
    voice.speak("Voice check finished.")
    log("finished")


if __name__ == "__main__":
    main()
