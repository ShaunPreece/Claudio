"""Writes down what VoiceOver says, each new phrase with its time, until
stopped. Run it during a VoiceOver check so the result is a record rather than
a memory: `.venv/bin/python DevTools/voiceover_listen.py [log file]`.

VoiceOver answers only for its latest phrase, so this asks ten times a second;
a phrase replaced sooner than that is missed, and the same phrase spoken twice
in a row is written once. It needs "Allow VoiceOver to be controlled with
AppleScript" in VoiceOver Utility's General category. It only reads: nothing
here moves VoiceOver or speaks.
"""

import sys
import time
from datetime import datetime

from AppKit import NSApplication, NSApplicationActivationPolicyProhibited
from Foundation import NSAppleScript


# Homebrew's framework Python starts as an app, and VoiceOver announces
# "Python is launched in the background" over whatever it was reading.
# A prohibited activation policy, set before the first Apple event, keeps
# the listener out of the app list.
NSApplication.sharedApplication().setActivationPolicy_(
    NSApplicationActivationPolicyProhibited)

ASK = NSAppleScript.alloc().initWithSource_(
    'tell application "VoiceOver" to get content of last phrase')


def last_phrase():
    result, error = ASK.executeAndReturnError_(None)
    return None if result is None else result.stringValue()


def main():
    out = open(sys.argv[1], "a", encoding="utf-8") if len(sys.argv) > 1 else sys.stdout
    previous = None
    try:
        while True:
            phrase = last_phrase()
            if phrase is not None and phrase != previous:
                stamp = datetime.now().strftime("%H:%M:%S.%f")[:-3]
                out.write(f"{stamp}  {phrase}\n")
                out.flush()
                previous = phrase
            time.sleep(0.1)
    except KeyboardInterrupt:
        pass
    finally:
        if out is not sys.stdout:
            out.close()


if __name__ == "__main__":
    main()
