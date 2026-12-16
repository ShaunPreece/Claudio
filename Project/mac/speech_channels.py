"""macOS's speech for the voice (`voice.channels`): the system voice through
AVSpeechSynthesizer, and VoiceOver.

VoiceOver reads the announcements of the app in front only, so a line for it
is posted by the Claudio window it is for (`MainFrame.say_line`), never
handed over from the background: `reader()` is None. AppleScript's `output`
could, but only after the user turns on VoiceOver's AppleScript control and
allows Automation, which a feature must not depend on. Nothing public stops
VoiceOver talking, so it is silenced as a person would: a tap of Control.
"""

import time
from contextlib import contextmanager

from applog import log


SILENCED_ALONE = None
READER_TAKES_LINES = False

# How long a sentence may take to start. The synthesiser reports speaking
# about 50 ms after it is asked; one that never starts is taken as said.
_START_S = 2
_POLL_S = 0.05


@contextmanager
def speech_thread():
    yield


def _speech_rate(rate):
    """-10 to 10, as App settings offers it, to AVSpeechUtterance's 0 to 1.
    0 is the system's default, 10 its fastest, -10 half the default: the
    slowest rates drawl too much to be wanted."""
    from AVFoundation import (
        AVSpeechUtteranceDefaultSpeechRate,
        AVSpeechUtteranceMaximumSpeechRate,
    )

    rate = max(-10, min(10, rate or 0))
    default = AVSpeechUtteranceDefaultSpeechRate
    if rate >= 0:
        return default + (AVSpeechUtteranceMaximumSpeechRate - default) * rate / 10
    return default * (1 + rate / 20)


def _pick_voice(voices, wanted, language):
    """The first of `voices` named `wanted`, preferring one in the user's
    `language`, else the first whose name contains it, else None. The same
    name is installed for several languages (Eddy, Flo, Reed and more)."""
    if not wanted:
        return None
    wanted = wanted.lower()
    named = [v for v in voices if str(v.name()).lower() == wanted]
    for voice in named:
        if str(voice.language()).split("-")[0] == language:
            return voice
    if named:
        return named[0]
    return next((v for v in voices if wanted in str(v.name()).lower()), None)


class SystemVoice:
    """The system voice. EACH SENTENCE HAS A SYNTHESISER OF ITS OWN: one used
    off the main thread speaks its first utterance and then never another,
    reporting silence. A new one speaks every time, and stops at once."""

    name = "system voice"
    blocks_until_spoken = True
    stops_by_poll = True
    takes_volume = True

    def __init__(self, voice_name=None, rate=None):
        self._voice_name = voice_name
        self._rate = rate
        self._voice = None
        self._voice_found = False
        self._speaking = None

    def available(self):
        try:
            import AVFoundation  # noqa: F401
        except ImportError:
            return False
        return True

    def _chosen_voice(self):
        if not self._voice_found:
            from AVFoundation import AVSpeechSynthesisVoice
            from Foundation import NSLocale

            self._voice = _pick_voice(
                AVSpeechSynthesisVoice.speechVoices(), self._voice_name,
                str(NSLocale.currentLocale().languageCode()))
            if self._voice_name and self._voice is None:
                log(f"voice: no system voice named {self._voice_name!r}, "
                    "the default speaks", name="voice")
            self._voice_found = True
        return self._voice

    def speak(self, text, interrupt=False, poll=None, volume=1.0):
        from AVFoundation import AVSpeechSynthesizer, AVSpeechUtterance

        utterance = AVSpeechUtterance.speechUtteranceWithString_(text)
        utterance.setVolume_(volume)
        voice = self._chosen_voice()
        if voice is not None:
            utterance.setVoice_(voice)
        utterance.setRate_(_speech_rate(self._rate))
        synthesiser = AVSpeechSynthesizer.alloc().init()
        self._speaking = synthesiser
        try:
            synthesiser.speakUtterance_(utterance)
            started = False
            give_up = time.monotonic() + _START_S
            while True:
                if synthesiser.isSpeaking():
                    started = True
                elif started or time.monotonic() > give_up:
                    return True
                if poll is not None and poll():
                    _stop(synthesiser)
                    return False
                time.sleep(_POLL_S)
        finally:
            self._speaking = None

    def silence(self):
        synthesiser = self._speaking
        if synthesiser is not None:
            _stop(synthesiser)

    def close(self):
        self.silence()


class _VoiceOverWatch:
    """VoiceOver starting to talk during a line: quiet, then running. Only a
    start counts, because VoiceOver's output runs on for seconds after it
    stops (`mac.selfdrive.reader_audio`), so running as the line begins says
    nothing. Reports each start once, and logs it."""

    def __init__(self, audio, text):
        self._audio = audio
        self._text = text
        self._began = time.monotonic()
        self._was_quiet = False

    def started(self):
        try:
            playing = self._audio.playing()
        except Exception:
            return False
        if playing is False:
            self._was_quiet = True
            return False
        if playing and self._was_quiet:
            self._was_quiet = False
            log(f"voice: VoiceOver started talking "
                f"{time.monotonic() - self._began:.1f}s into "
                f"{self._text[:70]!r}", name="voice")
            return True
        return False


_voiceover_audio = None


def reader_watch(text):
    global _voiceover_audio
    if _voiceover_audio is None:
        from mac.voiceover_audio import VoiceOverAudio

        _voiceover_audio = VoiceOverAudio()
    return _VoiceOverWatch(_voiceover_audio, text)


def _stop(synthesiser):
    from AVFoundation import AVSpeechBoundaryImmediate

    synthesiser.stopSpeakingAtBoundary_(AVSpeechBoundaryImmediate)


def voiceover_on():
    """Whether VoiceOver is running; False, logged, when macOS will not
    say."""
    try:
        from AppKit import NSWorkspace

        return bool(NSWorkspace.sharedWorkspace().isVoiceOverEnabled())
    except Exception as exc:
        log(f"voice: could not ask whether VoiceOver is on: {exc!r}",
            name="voice")
        return False


class ControlTapSilencer:
    """VoiceOver stops talking at a press of Control. The key also reaches
    the app in front, as Windows' Ctrl tap does. Posted from a private event
    source, so the voice key, which hears only the keyboard's own events,
    does not take it for half a double tap."""

    name = "keystroke"

    def silence(self):
        _tap_control()


_CONTROL_KEYCODE = 59
_post_refused_logged = False

def _tap_control():
    """Needs the Accessibility permission: without it macOS drops posted
    events without a word, so the lack is logged once."""
    global _post_refused_logged
    import Quartz

    if not Quartz.CGPreflightPostEventAccess():
        if not _post_refused_logged:
            log("voice: Claudio may not post keys (Accessibility), so "
                "VoiceOver cannot be silenced", name="voice")
            _post_refused_logged = True
        return
    source = Quartz.CGEventSourceCreate(Quartz.kCGEventSourceStatePrivate)
    down = Quartz.CGEventCreateKeyboardEvent(source, _CONTROL_KEYCODE, True)
    Quartz.CGEventSetFlags(down, Quartz.kCGEventFlagMaskControl)
    up = Quartz.CGEventCreateKeyboardEvent(source, _CONTROL_KEYCODE, False)
    Quartz.CGEventSetFlags(up, 0)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, down)
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, up)


def system_voice(voice_name, rate):
    voice = SystemVoice(voice_name, rate)
    return voice if voice.available() else None


def reader():
    return None


def silencer(excluding=None):
    if not voiceover_on():
        return None
    return ControlTapSilencer()
