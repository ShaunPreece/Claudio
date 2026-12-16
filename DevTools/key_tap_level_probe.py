"""Which keys reach a listen-only event tap at the hardware (HID) level and
at the session level, side by side. With VoiceOver's Quick Nav on, VoiceOver
keeps arrow keys and single letters, and the question is whether a tap at
the HID level sees them before it does (`mac/selfdrive/presence`).

Listen only: nothing is changed or posted. Needs Input Monitoring.
Run: .venv/bin/python DevTools/key_tap_level_probe.py [seconds], then press
keys in any app.
"""

import subprocess
import sys
import threading
import time

import Quartz


_NAMES = {Quartz.kCGHIDEventTap: "HID    ",
          Quartz.kCGSessionEventTap: "session"}


def _watch(level, until):
    def on_event(_proxy, kind, event, _refcon):
        if kind == Quartz.kCGEventKeyDown:
            code = Quartz.CGEventGetIntegerValueField(
                event, Quartz.kCGKeyboardEventKeycode)
            pid = Quartz.CGEventGetIntegerValueField(
                event, Quartz.kCGEventSourceUnixProcessID)
            print(f"{time.strftime('%H:%M:%S')} {_NAMES[level]} key {code} "
                  f"from pid {pid}", flush=True)
        return event

    tap = Quartz.CGEventTapCreate(
        level, Quartz.kCGHeadInsertEventTap,
        Quartz.kCGEventTapOptionListenOnly,
        Quartz.CGEventMaskBit(Quartz.kCGEventKeyDown), on_event, None)
    if tap is None:
        print(f"{_NAMES[level]}: no tap (Input Monitoring?)", flush=True)
        return
    source = Quartz.CFMachPortCreateRunLoopSource(None, tap, 0)
    Quartz.CFRunLoopAddSource(Quartz.CFRunLoopGetCurrent(), source,
                              Quartz.kCFRunLoopCommonModes)
    Quartz.CGEventTapEnable(tap, True)
    Quartz.CFRunLoopRunInMode(Quartz.kCFRunLoopDefaultMode,
                              until - time.monotonic(), False)
    Quartz.CGEventTapEnable(tap, False)


def main():
    # PyObjC loads these lazily and is not safe doing so from two threads
    # at once: the second thread raised KeyError for CGEventTapCreate.
    for name in ("CGEventTapCreate", "CGEventGetIntegerValueField",
                 "CFMachPortCreateRunLoopSource", "CFRunLoopAddSource",
                 "CFRunLoopGetCurrent", "CGEventTapEnable",
                 "CFRunLoopRunInMode", "CGEventMaskBit"):
        getattr(Quartz, name)
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 20
    until = time.monotonic() + seconds
    threads = [threading.Thread(target=_watch, args=(level, until))
               for level in _NAMES]
    for thread in threads:
        thread.start()
    # Said aloud: the user is in another app and cannot see when the watch
    # begins and ends.
    subprocess.run(["say", "Ready"])
    print(f"{time.strftime('%H:%M:%S')} watching for {seconds:g} s.",
          flush=True)
    for thread in threads:
        thread.join()
    subprocess.run(["say", "Finished"])


if __name__ == "__main__":
    main()
