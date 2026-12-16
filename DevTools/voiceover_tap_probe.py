"""Does a Core Audio process tap on VoiceOver fall to silence between its
phrases? Prints VoiceOver's level every tenth of a second for `seconds`
(default 15), with times to set beside DevTools/voiceover_listen.py's
transcript: `.venv/bin/python DevTools/voiceover_tap_probe.py [seconds]`.

macOS 14.2 and later. The first run asks for System Audio Recording, for the
Python that runs it. The tap is private and leaves VoiceOver audible; the
tap and its aggregate device are destroyed however the probe ends.

The tap is read as an input device through PortAudio: a private aggregate
device holding only the tap is visible to the process that made it.
"""

import sys
import time
import uuid
from datetime import datetime
from pathlib import Path

import numpy as np
from AppKit import NSApplication, NSApplicationActivationPolicyProhibited
from Foundation import NSDictionary


# Before the first Apple event: otherwise VoiceOver announces "Python is
# launched in the background" over what it was reading.
NSApplication.sharedApplication().setActivationPolicy_(
    NSApplicationActivationPolicyProhibited)

import ctypes  # noqa: E402

import CoreAudio as ca  # noqa: E402


sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "Project"))
from mac import core_audio  # noqa: E402
from mac import voiceover_audio as vo  # noqa: E402


RATE = 16000
BLOCK_S = 0.1


def _process_object(pid):
    return core_audio.read(core_audio.SYSTEM_OBJECT, vo.PID_TO_PROCESS, ctypes.c_uint32,
                    ctypes.c_int32(pid))


def _make_tap(process):
    description = ca.CATapDescription.alloc()\
        .initStereoMixdownOfProcesses_([process])
    description.setPrivate_(True)
    status, tap = ca.AudioHardwareCreateProcessTap(description, None)
    if status:
        raise RuntimeError(f"AudioHardwareCreateProcessTap failed: {status}")
    return tap, str(description.UUID().UUIDString())


def _key(constant):
    """PyObjC gives these dictionary keys as the C header's bytes; Core Audio
    crashes on a dictionary keyed by anything but strings."""
    return constant.decode() if isinstance(constant, bytes) else constant


def _make_device(tap_uid, name):
    settings = NSDictionary.dictionaryWithDictionary_({
        _key(ca.kAudioAggregateDeviceNameKey): name,
        _key(ca.kAudioAggregateDeviceUIDKey): str(uuid.uuid4()),
        _key(ca.kAudioAggregateDeviceIsPrivateKey): True,
        _key(ca.kAudioAggregateDeviceTapAutoStartKey): True,
        _key(ca.kAudioAggregateDeviceTapListKey): [
            {_key(ca.kAudioSubTapUIDKey): tap_uid}],
    })
    status, device = ca.AudioHardwareCreateAggregateDevice(settings, None)
    if status:
        raise RuntimeError(f"AudioHardwareCreateAggregateDevice failed: "
                           f"{status}")
    return device


def _input_index(sd, name):
    for index, info in enumerate(sd.query_devices()):
        if info["name"] == name and info["max_input_channels"]:
            return index
    return None


def main():
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 15.0
    pid = vo.voiceover_pid()
    if pid is None:
        sys.exit("VoiceOver is not running.")
    process = _process_object(pid)
    if not process:
        sys.exit("Core Audio does not list VoiceOver yet: let it speak once.")
    name = f"voiceover-tap-probe-{uuid.uuid4().hex[:6]}"
    tap = device = None
    try:
        tap, tap_uid = _make_tap(process)
        device = _make_device(tap_uid, name)
        # Imported only now: PortAudio lists devices when it starts, and the
        # aggregate device must exist by then.
        import sounddevice as sd

        index = _input_index(sd, name)
        if index is None:
            sys.exit("The tap's device is not listed as an input.")
        channels = sd.query_devices(index)["max_input_channels"]
        print(f"tapping VoiceOver (pid {pid}) for {seconds:g} s", flush=True)
        block = int(RATE * BLOCK_S)
        with sd.InputStream(device=index, samplerate=RATE, channels=channels,
                            dtype="float32", blocksize=block) as stream:
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                audio, _overflowed = stream.read(block)
                rms = float(np.sqrt((audio ** 2).mean()))
                stamp = datetime.now().strftime("%H:%M:%S.%f")[:-3]
                bar = "#" * min(60, int(rms * 600))
                print(f"{stamp}  {rms:.4f}  {bar}", flush=True)
    finally:
        if device is not None:
            ca.AudioHardwareDestroyAggregateDevice(device)
        if tap is not None:
            ca.AudioHardwareDestroyProcessTap(tap)


if __name__ == "__main__":
    main()
