"""Which processes Core Audio says are playing sound, sampled every 50 ms,
written as each starts and stops. Run it while VoiceOver speaks to see whether
"VoiceOver is talking" can be read without any permission: macOS 14 and later
list every process using audio, with whether its output is running
(kAudioProcessPropertyIsRunningOutput).

Run: .venv/bin/python DevTools/reader_output_probe.py [seconds]
It only reads; nothing here plays or records sound.
"""

import ctypes
import ctypes.util
import os
import sys
import time
from datetime import datetime


CA = ctypes.CDLL(ctypes.util.find_library("CoreAudio"))


def fourcc(code):
    return int.from_bytes(code.encode(), "big")


class Address(ctypes.Structure):
    _fields_ = [("selector", ctypes.c_uint32), ("scope", ctypes.c_uint32),
                ("element", ctypes.c_uint32)]


SYSTEM = 1
GLOBAL = fourcc("glob")
PROCESSES = fourcc("prs#")
PID = fourcc("ppid")
RUNNING_OUTPUT = fourcc("piro")

CA.AudioObjectGetPropertyDataSize.argtypes = [
    ctypes.c_uint32, ctypes.POINTER(Address), ctypes.c_uint32, ctypes.c_void_p,
    ctypes.POINTER(ctypes.c_uint32)]
CA.AudioObjectGetPropertyData.argtypes = [
    ctypes.c_uint32, ctypes.POINTER(Address), ctypes.c_uint32, ctypes.c_void_p,
    ctypes.POINTER(ctypes.c_uint32), ctypes.c_void_p]


def get(obj, selector, ctype):
    address = Address(selector, GLOBAL, 0)
    value = ctype()
    size = ctypes.c_uint32(ctypes.sizeof(value))
    status = CA.AudioObjectGetPropertyData(obj, ctypes.byref(address), 0, None,
                                           ctypes.byref(size), ctypes.byref(value))
    return value.value if status == 0 else None


def processes():
    address = Address(PROCESSES, GLOBAL, 0)
    size = ctypes.c_uint32()
    if CA.AudioObjectGetPropertyDataSize(SYSTEM, ctypes.byref(address), 0, None,
                                         ctypes.byref(size)):
        return []
    ids = (ctypes.c_uint32 * (size.value // 4))()
    if CA.AudioObjectGetPropertyData(SYSTEM, ctypes.byref(address), 0, None,
                                     ctypes.byref(size), ids):
        return []
    return list(ids)


def name(pid):
    try:
        return os.popen(f"ps -o comm= -p {pid}").read().strip().rsplit("/", 1)[-1]
    except OSError:
        return "?"


def main():
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 60
    names = {}
    playing = set()
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        now = set()
        for obj in processes():
            if get(obj, RUNNING_OUTPUT, ctypes.c_uint32):
                pid = get(obj, PID, ctypes.c_int32)
                if pid not in names:
                    names[pid] = name(pid)
                now.add(pid)
        stamp = datetime.now().strftime("%H:%M:%S.%f")[:-3]
        for pid in now - playing:
            print(f"{stamp}  start  {names[pid]} ({pid})", flush=True)
        for pid in playing - now:
            print(f"{stamp}  stop   {names[pid]} ({pid})", flush=True)
        playing = now
        time.sleep(0.05)


if __name__ == "__main__":
    main()
