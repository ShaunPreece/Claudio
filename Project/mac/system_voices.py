"""macOS's voices (`system_voices`): the ones AVSpeechSynthesizer speaks in,
by name, which `mac.speech_channels` finds a chosen one by. A name installed
for several languages is listed once."""

from applog import log


def names():
    try:
        from AVFoundation import AVSpeechSynthesisVoice

        found = [str(voice.name())
                 for voice in AVSpeechSynthesisVoice.speechVoices()]
    except Exception as exc:
        log(f"settings: system voices could not be listed: {exc}")
        return []
    return sorted(set(found), key=str.casefold)
