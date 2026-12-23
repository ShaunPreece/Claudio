"""Where Self Drive's words come out, and how the user's screen reader is
silenced while they do.

Claudio's ordinary speech is a UIA notification raised by its own window,
which a screen reader reads only while the Claudio window has focus. A run
keeps focus on the app being driven, so it needs a channel that does not care
where focus is:

  - SAPI, which ships with Windows. Its own voice, so it can be told from the
    page being read. The default (see `detect`).
  - NVDA, through its controller client.
  - JAWS, through its COM API.

An always-on-top window with a live region is NOT an option: screen readers
process live regions for the FOREGROUND window only. Topmost is Z-order, not
focus.

A channel says whether `speak` returns only once the words have been said
(`blocks_until_spoken`): SAPI and NVDA 2024.1 or newer do, JAWS does not. The
narrator estimates the rest.
"""

import ctypes
import ctypes.wintypes
import os
import re
import sys
import threading

from . import apps


def _bundled(name):
    """Path to a DLL shipped beside the app, frozen or not."""
    if getattr(sys, "frozen", False):
        return os.path.join(getattr(sys, "_MEIPASS", ""), name)
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "bin", name)


class Channel:
    """One way of getting words out. Subclasses are cheap to construct and
    report availability rather than raising, so detection can try each in turn."""

    name = "none"
    # True if speak() returns only once the words have actually been said.
    blocks_until_spoken = False
    # True if speak() is cut short by its poll, so silence() need not be
    # sent from another thread (`voice.channels`).
    stops_by_poll = False
    # True if speak() takes a `volume`, a share of the normal level.
    takes_volume = False
    # True after a speak() whose line the user cut off, where the channel can
    # tell. Apart from speak()'s own answer, because a drive treats a line
    # that was not spoken as a failed channel.
    cut_off = False

    def available(self):
        return False

    def speak(self, text, interrupt=False, poll=None):
        """`poll`, where the channel can use it, is called while speaking and
        may return True to cut the utterance short."""
        raise NotImplementedError

    def silence(self):
        """Drop whatever is queued or in flight. Called by the abort hotkey."""

    def close(self):
        pass


# The space before the last word with anything in it to pronounce.
_LAST_WORD = re.compile(r"\s(?=\S*\w\S*\W*$)")

# Where the line on each thread has got to: `reached` is a `_moment` once its
# mark is spoken. By thread, because NVDA's client takes one callback for the
# whole process and calls it on the thread that is waiting in `speakSsml`.
_line = threading.local()


@ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_wchar_p)
def _mark_reached(_name):
    _line.reached = _moment()
    return 0


def _moment():
    """Now, as the tick count and the pointer's place, for `_key_since`."""
    return ctypes.windll.kernel32.GetTickCount() & 0xFFFFFFFF, _pointer()


def _pointer():
    point = ctypes.wintypes.POINT()
    ctypes.windll.user32.GetCursorPos(ctypes.byref(point))
    return point.x, point.y


def _key_since(moment):
    """Has a key been pressed since `moment`? Windows reports the last input
    of any kind, so input while the pointer moved is taken for the mouse,
    which stops no speech."""
    tick, pointer = moment
    # LASTINPUTINFO: its own size, then the tick count of the last input.
    last = (ctypes.wintypes.DWORD * 2)(8, 0)
    if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(last)):
        return False
    # The tick count wraps every 49 days.
    later = (last[1] - tick) & 0xFFFFFFFF
    return 0 < later < 0x80000000 and _pointer() == pointer


class NvdaChannel(Channel):
    """Speak through a running NVDA, from any process, regardless of focus.

    Needs nvdaControllerClient.dll beside the app; `pickup.spec` must bundle it
    explicitly, since it is loaded by name. Absent, or NVDA not running, means
    unavailable, never an error.

    `nvdaController_speakSsml` with `asynchronous` false returns only once NVDA
    has finished the utterance. It needs NVDA 2024.1 or newer; older copies
    answer 1717 (RPC_S_UNKNOWN_IF) and fall back to `speakText`, which cannot
    report completion.

    ITS ANSWER CANNOT BE TRUSTED FOR A LINE THAT WAS CUT OFF. NVDA stops the
    synthesiser before it reports the cut, and a synthesiser that answers a
    stop with "done speaking" gets in first, so the call returns success
    (NVDA 2026.3.2 with Tiflotecnia Voices: every cut line). `cut_off` goes by
    a mark ahead of the last word instead, which a cut line never reaches. Not
    a mark at the end: NVDA delivers marks through a queue and "done" straight
    from the synthesiser, so an end mark can be lost on a line heard whole. A
    key pressed after the mark covers the last word and the silence after it.
    """

    name = "NVDA"
    blocks_until_spoken = True

    # speakSsml's symbolLevel: -1 keeps the user's own punctuation setting.
    SYMBOL_LEVEL_UNCHANGED = -1
    PRIORITY_NORMAL = 0
    # SPEECH_PRIORITY_NOW. THIS IS THE INTERRUPT, not cancelSpeech followed by
    # speak, which returns 1223 (ERROR_CANCELLED) whether or not it spoke:
    # measured 16 ms when dropped, 547 ms when spoken, same code.
    PRIORITY_NOW = 2
    RPC_S_UNKNOWN_IF = 1717
    ERROR_CANCELLED = 1223

    def __init__(self):
        self._dll = None
        self._ssml = True
        try:
            self._dll = ctypes.windll.LoadLibrary(_bundled("nvdaControllerClient.dll"))
            self._dll.nvdaController_setOnSsmlMarkReachedCallback(_mark_reached)
        except OSError:
            self._dll = None

    def available(self):
        # testIfRunning answers 0 when NVDA is up. Not cached: NVDA can be
        # started or quit mid-session.
        return self._dll is not None and self._dll.nvdaController_testIfRunning() == 0

    def speak(self, text, interrupt=False, poll=None):
        self.cut_off = False
        if self._ssml:
            ssml, marked = _marked(text)
            # With one word there is no mark, and the whole line is covered
            # by the key.
            _line.reached = None if marked else _moment()
            result = self._dll.nvdaController_speakSsml(
                ssml,
                self.SYMBOL_LEVEL_UNCHANGED,
                self.PRIORITY_NOW if interrupt else self.PRIORITY_NORMAL,
                False,  # synchronous: return only once it has been spoken
            )
            if result != self.RPC_S_UNKNOWN_IF:
                self.cut_off = (result == self.ERROR_CANCELLED
                                or _line.reached is None
                                or _key_since(_line.reached))
                return result == 0
            # Too old for the version 2 API: stop promising completion.
            self._ssml = False
            self.blocks_until_spoken = False
        # The old API's interrupt is cancel then speak, whose answer is
        # unreliable. Report success: a false failure ends the drive with an
        # error, while a false success costs at most a clipped sentence.
        if interrupt:
            self._dll.nvdaController_cancelSpeech()
            self._dll.nvdaController_speakText(text)
            return True
        return self._dll.nvdaController_speakText(text) == 0

    def silence(self):
        # Stops a say-all outright, though called from another process.
        if self._dll is not None:
            self._dll.nvdaController_cancelSpeech()


class JawsChannel(Channel):
    """Speak through a running JAWS via its COM API."""

    name = "JAWS"

    # JAWS' main window class, checked BEFORE the COM object is created:
    # FreedomSci.JawsApi is a registered local server, and dispatching it where
    # JAWS is merely installed succeeds and can start JAWS outright.
    WINDOW_CLASS = "JFWUI2"

    def __init__(self):
        # One connection per thread. FreedomSci.JawsApi is an out-of-process
        # server, so what Dispatch returns is a proxy bound to the apartment
        # that made it, and every call from another thread fails with
        # RPC_E_WRONG_THREAD. The silencer is found on one thread and used on
        # the narrator's, so a shared proxy never silences anything.
        self._local = threading.local()

    def _connect(self):
        api = getattr(self._local, "api", None)
        if api is None:
            import win32com.client

            api = win32com.client.Dispatch("FreedomSci.JawsApi")
            self._local.api = api
        return api

    def available(self):
        import win32gui

        try:
            if not win32gui.FindWindow(self.WINDOW_CLASS, None):
                return False
            return bool(self._connect())
        except Exception:
            return False

    def speak(self, text, interrupt=False, poll=None):
        # SayString's second argument is "flush": True discards what JAWS is
        # currently saying, which is what interrupt means here.
        return bool(self._connect().SayString(text, bool(interrupt)))

    def silence(self):
        # The API's own StopSpeech method returns without error and does not
        # stop speech (confirmed against JAWS 2026). Running the StopSpeech
        # script function does, and reports whether it ran.
        # Raises: the narrator logs a failure and the abort key absorbs one.
        # Swallowed here, a silencer that never works looks like one that does.
        if not self._connect().RunFunction("StopSpeech"):
            raise RuntimeError("JAWS would not run StopSpeech")


class SapiChannel(Channel):
    """Speak through Windows' own synthesiser.

    The COM voice must stay on the thread that created it: SAPI is
    apartment-threaded, and a voice driven from another thread fails in ways
    that look like a hang. The narrator owns one thread for this.
    """

    name = "Windows speech"
    blocks_until_spoken = True
    stops_by_poll = True

    # ISpVoice::Speak flags (sapi.h). Speaking is asynchronous so an utterance
    # can be cut short; PURGEBEFORESPEAK drops whatever is queued behind it.
    ASYNC = 1
    PURGE = 2

    def __init__(self, voice_name=None, rate=None):
        # voice_name: substring of an installed voice's name. Best different
        # from the screen reader's voice, so the two can be told apart.
        self._voice = None
        self._voice_name = voice_name
        self._rate = rate

    def _connect(self):
        if self._voice is None:
            import win32com.client

            self._voice = win32com.client.Dispatch("SAPI.SpVoice")
            if self._voice_name:
                _select_voice(self._voice, self._voice_name)
            if self._rate is not None:
                self._voice.Rate = self._rate
        return self._voice

    def available(self):
        try:
            return bool(self._connect())
        except Exception:
            return False

    def speak(self, text, interrupt=False, poll=None):
        """Speak and wait. `poll` is called every 60ms while speaking and may
        return True to cut the utterance short (the abort hotkey)."""
        voice = self._connect()
        voice.Speak(text, self.ASYNC | (self.PURGE if interrupt else 0))
        while True:
            # WaitUntilDone returns True once the queue drained and False on
            # timeout, so this waits without blocking uninterruptibly.
            if voice.WaitUntilDone(60):
                return True
            if poll is not None and poll():
                self.silence()
                return False

    def silence(self):
        if self._voice is not None:
            self._voice.Speak("", self.ASYNC | self.PURGE)

    def voices(self):
        voice = self._connect()
        tokens = voice.GetVoices()
        return [str(tokens.Item(i).GetDescription()) for i in range(tokens.Count)]


def _marked(text):
    """`text` as SSML with a mark ahead of its last word, and whether it has
    one: a line of one word has nothing to put it after."""
    space = _LAST_WORD.search(text)
    if space is None or not text[:space.start()].strip():
        return f"<speak>{_xml_escape(text)}</speak>", False
    before, last = text[:space.end()], text[space.end():]
    return (f'<speak>{_xml_escape(before)}<mark name="last"/>'
            f"{_xml_escape(last)}</speak>"), True


def _xml_escape(text):
    """Make text safe inside SSML. Unescaped, a label like "Save & Close" makes
    NVDA reject the whole utterance."""
    return (
        text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    )


def _select_voice(voice, wanted):
    """Point `voice` at the first installed voice whose name contains `wanted`.

    Stays on the default when nothing matches: the wrong voice is cosmetic.
    """
    wanted = wanted.lower()
    tokens = voice.GetVoices()
    for i in range(tokens.Count):
        token = tokens.Item(i)
        if wanted in str(token.GetDescription()).lower():
            voice.Voice = token
            return True
    return False


def detect(voice_name=None, rate=None):
    """Pick a channel. OUR OWN VOICE FIRST, the user's screen reader second.

    Speaking through the reader loses to a page load: the reader talks for
    seconds, and an announcement that interrupted correctly is buried under the
    next wave of page speech. A voice of our own is
    distinguishable by sound alone, and the reader is silenced separately by
    `silencer()`.
    """
    candidates = [SapiChannel(voice_name, rate), NvdaChannel(), JawsChannel()]
    for channel in candidates:
        if channel.available():
            return channel
    return None


def reader_running():
    """Is a screen reader running that we have no API for?

    Narrator by name, the case this exists for. `SPI_GETSCREENREADER` is NOT
    dependable (it can answer False with NVDA running), so it is only a
    second chance. Advisory: a wrong answer costs one stray Ctrl or one
    collision.
    """
    if apps.process_running("narrator.exe"):
        return True
    value = ctypes.c_int(0)
    SPI_GETSCREENREADER = 0x0046
    ctypes.windll.user32.SystemParametersInfoW(
        SPI_GETSCREENREADER, 0, ctypes.byref(value), 0
    )
    return bool(value.value)


class CtrlTapSilencer:
    """Stop a screen reader by pressing Ctrl at it.

    The fallback for a reader with no API, in practice Narrator. Ctrl stops
    speech in NVDA, JAWS and Narrator alike. Second choice because the key also
    reaches the app in the foreground, and a reader can be set to ignore keys
    injected by other applications. Where it is ignored, nothing silences the
    reader, and the narration's own distinct voice is what tells the two apart.
    """

    name = "keystroke"

    def silence(self):
        from . import native

        native.tap_ctrl()


class ReaderGroup:
    """Every running reader with an API, silenced together: NVDA and JAWS can
    both be running, and each talks over the narration."""

    def __init__(self, readers):
        self._readers = list(readers)

    @property
    def name(self):
        return " and ".join(reader.name for reader in self._readers)

    def silence(self):
        """Silence each reader, dropping any that refuse. Raises only once
        none is left, so one reader quitting does not drop the others."""
        from applog import log

        failures = []
        for reader in list(self._readers):
            try:
                reader.silence()
            except Exception as exc:
                self._readers.remove(reader)
                failures.append(f"{reader.name}: {exc}")
                log(f"silence: {reader.name} refused, dropping it: {exc}")
        if not self._readers:
            raise RuntimeError("; ".join(failures))


def silencer(excluding=None):
    """Something that can shut the user's screen reader up, or None.

    Separate from the narration channel: in our own voice, speaking does not
    interrupt the reader. Only readers appear here, never SAPI, which would cut
    off the sentence being protected. `excluding` names the reader we are
    speaking through, which speaking already interrupts.

    Call it on the thread that will silence: JAWS is COM, and its connection
    belongs to the thread that made it (see `JawsChannel`).
    """
    readers = [c for c in (NvdaChannel(), JawsChannel()) if c.available()]
    if any(reader.name == excluding for reader in readers):
        # Not the keystroke fallback either: Ctrl would cut off our own line.
        readers = [r for r in readers if r.name != excluding]
        return readers[0] if readers else None
    if len(readers) > 1:
        return ReaderGroup(readers)
    if readers:
        return readers[0]
    if reader_running():
        return CtrlTapSilencer()
    return None
