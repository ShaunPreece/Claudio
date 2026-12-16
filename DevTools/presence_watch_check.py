"""Runs Self Drive's Mac presence watcher (`mac/selfdrive/presence.Watcher`)
on its own, outside a drive, and prints each key it judges with the
verdict, then whether it would have paused the drive. Rearmed after each
pause, so every key press is reported.

Listen only. Needs Input Monitoring. Prints key codes, so do not type
anything private while it runs.
Run: .venv/bin/python DevTools/presence_watch_check.py [seconds]
"""

import os
import subprocess
import sys
import time


sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "Project"))

import Quartz

from mac.selfdrive import presence


_judge = presence.judge_key


def _judged(stamp, flags, echoed):
    verdict = _judge(stamp, flags, echoed)
    print(f"{time.strftime('%H:%M:%S')} key judged {verdict}: stamp {stamp}, "
          f"flags {flags:#x}", flush=True)
    return verdict


def main():
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 30
    presence.judge_key = _judged
    watcher = None

    def paused(what):
        print(f"{time.strftime('%H:%M:%S')} WOULD PAUSE on {what}", flush=True)
        watcher.rearm()

    watcher = presence.Watcher(paused)
    watcher.start()
    # Said aloud, as the user is in another app pressing keys and cannot
    # see when the watch begins and ends.
    subprocess.run(["say", "Ready"])
    print(f"{time.strftime('%H:%M:%S')} watching for {seconds:g} s.",
          flush=True)
    time.sleep(seconds)
    watcher.stop()
    subprocess.run(["say", "Finished"])


if __name__ == "__main__":
    Quartz.CGEventGetFlags  # loaded before the tap's thread asks for it
    main()
