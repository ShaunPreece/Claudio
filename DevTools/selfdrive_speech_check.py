"""Does Self Drive's narration actually work on this machine, and does it BLOCK?

The blocking question is the one worth measuring. A channel that returns before
the words are out will let a click land while its own description is still being
read, and nothing about the call looks different when it does. So this times a
long utterance: a blocking channel takes about as long as the sentence, a
non-blocking one returns in milliseconds.

Makes noise. Speaks several lines and plays both cues, about fifteen seconds.

    python DevTools/selfdrive_speech_check.py
"""
import os
import sys
import time


sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "Project"))

import sounds
from selfdrive import narrator as nar
from win.selfdrive import speech


LONG = (
    "This is a long sentence, spoken to measure whether the call that produced "
    "it waits for it to finish, or returns straight away and lets the next "
    "thing happen over the top of it."
)


def main():
    print("Channels:")
    for channel in (speech.NvdaChannel(), speech.JawsChannel(), speech.SapiChannel()):
        print(f"  {channel.name:16s} available={channel.available()}"
              f"  blocks={channel.blocks_until_spoken}")

    chosen = speech.detect()
    if chosen is None:
        print("\nNo channel available. Self Drive would refuse to start.")
        return 1
    print(f"\nChosen: {chosen.name}, claims blocks={chosen.blocks_until_spoken}\n")

    n = nar.Narrator(channel=chosen)

    print("Cue: step announcement")
    length = sounds.play_full(nar.CUE_STEP)
    print(f"  cue length {length:.2f}s")
    time.sleep(max(length, 0.4))

    print("Cue: waiting for you")
    length = sounds.play_full(nar.CUE_ASK)
    print(f"  cue length {length:.2f}s")
    time.sleep(max(length, 0.8))

    print("Speaking a short line with its cue.")
    n.announce("About to click the Submit button.")

    print("Timing a long utterance.")
    started = time.monotonic()
    n.say(LONG)
    elapsed = time.monotonic() - started
    print(f"  say() returned after {elapsed:.2f}s")
    verdict = "BLOCKS until spoken" if elapsed > 3.0 else "returns immediately"
    print(f"  verdict: {verdict}")
    if chosen.blocks_until_spoken != (elapsed > 3.0):
        print("  MISMATCH: the channel's blocks_until_spoken does not match what it did.")

    print("Interrupting a long utterance after one second.")
    import threading

    threading.Timer(1.0, n.abort).start()
    started = time.monotonic()
    try:
        n.say(LONG)
        print(f"  finished normally after {time.monotonic() - started:.2f}s")
    except nar.Aborted:
        print(f"  cut off after {time.monotonic() - started:.2f}s (correct)")
    n.clear_abort()

    n.say("Speech check finished.")
    n.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
