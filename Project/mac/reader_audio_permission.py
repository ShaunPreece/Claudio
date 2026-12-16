"""macOS's permission to hear VoiceOver (`reader_audio_permission`): System
Audio Recording, which the tap on VoiceOver's audio needs
(`mac.voiceover_tap`). macOS asks for it the first time a tap is made, so no
tap is made until the user has agreed (`settings.READER_AUDIO_ALLOWED`).

There is no public call that reads macOS's answer, and a tap it refused
records silence rather than failing. So a second request cannot tell whether
the first was refused, and goes to the settings page instead."""

import subprocess

import settings
from mac import voiceover_audio, voiceover_tap


NEEDED = True

_SETTINGS = ("x-apple.systempreferences:com.apple.preference.security"
             "?Privacy_ScreenCapture")


def reader_on():
    return voiceover_audio.voiceover_pid() is not None


def allow():
    """Making the tap is what raises macOS's prompt, so it is made now, from
    the window in front, rather than at the next line spoken."""
    settings.save({settings.READER_AUDIO_OFFERED: True,
                   settings.READER_AUDIO_ALLOWED: True})
    voiceover_tap.sounding()


def open_settings():
    subprocess.Popen(["open", _SETTINGS])
