"""Whether VoiceOver is making sound, read from Core Audio.

macOS 14 and later list every process using audio as a Core Audio object, and
say whether its output is running (kAudioProcessPropertyIsRunningOutput).
VoiceOver's starts within about 0.06 seconds of a line beginning, but runs on
after the line ends, so it does not show that VoiceOver has stopped
(DevTools/reader_output_probe.py). No permission is needed to read it, unlike
a tap on the audio itself (`voiceover_tap`).

macOS gives no other sign that VoiceOver has finished a line: there is no
counterpart of iOS's announcement-finished notification.
"""

import ctypes

from AppKit import NSRunningApplication

from .core_audio import SYSTEM_OBJECT, fourcc, read


BUNDLE_ID = "com.apple.VoiceOver"

PID_TO_PROCESS = fourcc("id2p")
_RUNNING_OUTPUT = fourcc("piro")


def voiceover_pid():
    apps = NSRunningApplication.runningApplicationsWithBundleIdentifier_(
        BUNDLE_ID)
    return apps[0].processIdentifier() if apps.count() else None


class VoiceOverAudio:
    """`playing()` is True while VoiceOver's output runs, False while it is
    quiet, and None when that cannot be told: VoiceOver off, an older macOS,
    or VoiceOver not yet known to Core Audio, which happens until it has
    first made a sound."""

    def __init__(self):
        self._pid = None
        self._object = None

    def playing(self):
        pid = voiceover_pid()
        if pid is None:
            self._pid = self._object = None
            return None
        if pid != self._pid or not self._object:
            self._pid = pid
            self._object = read(SYSTEM_OBJECT, PID_TO_PROCESS,
                                 ctypes.c_uint32, ctypes.c_int32(pid))
        if not self._object:
            return None
        running = read(self._object, _RUNNING_OUTPUT, ctypes.c_uint32)
        if running is None:
            self._object = None
            return None
        return bool(running)
