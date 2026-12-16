"""macOS's permission to stop VoiceOver (`stop_reader_permission`):
Accessibility, without which the Control tap that stops VoiceOver is dropped
(`mac.speech_channels`). It belongs to the app, so the window that asks
grants it to the background Claudio too.

`AXIsProcessTrustedWithOptions` with the prompt option shows macOS's dialog,
whose Open System Settings button goes to the Accessibility page with Claudio
already listed. Asked from a process that is not in front, the dialog opens
behind, beeping until it is found."""

import ctypes
import ctypes.util
import subprocess

from applog import log


NEEDED = True

_SETTINGS = ("x-apple.systempreferences:com.apple.preference.security"
             "?Privacy_Accessibility")


def _services():
    services = ctypes.CDLL(ctypes.util.find_library("ApplicationServices"))
    services.AXIsProcessTrusted.restype = ctypes.c_bool
    services.AXIsProcessTrustedWithOptions.argtypes = [ctypes.c_void_p]
    services.AXIsProcessTrustedWithOptions.restype = ctypes.c_bool
    return services


def granted():
    try:
        return bool(_services().AXIsProcessTrusted())
    except OSError as exc:
        log(f"accessibility: could not ask: {exc!r}")
        return False


def ask():
    import objc
    from Foundation import NSDictionary

    options = NSDictionary.dictionaryWithDictionary_(
        {"AXTrustedCheckOptionPrompt": True})
    try:
        _services().AXIsProcessTrustedWithOptions(objc.pyobjc_id(options))
    except OSError as exc:
        log(f"accessibility: prompt not shown: {exc!r}")


def open_settings():
    subprocess.Popen(["open", _SETTINGS])
