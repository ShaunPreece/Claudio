"""Waiting for the user's screen reader to stop talking.

A silent drive is recorded for a demo, so the reader's speech IS the narration,
and a step that fires while it is still describing the last one cuts it off. No
screen reader reports when it has finished speech it chose to say itself (NVDA's
controller reports only our own), so this listens instead. Every process that
plays sound has an audio session with a peak meter, the one the Volume Mixer
shows, and the reader's going quiet is the end of its speech. Estimating the
length from the text is wrong at any other speech rate and misses the reader's
own speech; a fixed delay is either too short or wasted; an NVDA add-on serves
one reader and needs an install.

Only the reader's own processes are read, so music or an app's sounds cannot
hold a step. With no reader session on any output device, the default device
as a whole is read instead.

THE METER IS READ CONTINUOUSLY, by a `Listener` on a thread of its own, so the
silence while the model thinks about the next step counts towards the gap and
a step that arrives after the reader has finished goes straight through.
"""

import ctypes
import threading
import time
from ctypes import POINTER, byref, c_float, c_int, c_long, c_void_p, wintypes

from applog import log
from selfdrive.reader_wait import LONGEST, POLL  # noqa: F401  (LONGEST: tests)
from selfdrive.reader_wait import wait_until_quiet as _wait
from win.com import Interface
from win.guid import Guid, guid

from . import apps


# Processes whose sound is the reader's speech. nvda_slave.exe hosts the
# synthesisers NVDA cannot load into its own process. JAWS plays Vocalizer
# from jfw.exe but Eloquence from fsSynth32.exe, which is not a child of
# jfw.exe, so jfw.exe alone reads silence while Eloquence speaks.
# fsSynth64.exe is assumed by symmetry; only fsSynth32.exe is confirmed.
READER_PROCESSES = {"nvda.exe", "nvda_slave.exe", "jfw.exe", "fssynth32.exe",
                    "fssynth64.exe", "narrator.exe"}

# Silence this long ends the wait. Longer than any pause INSIDE an utterance
# (between sentences, or between a control's name and its type), which run to
# about half a second. A gap too long is trimmed from a recording afterwards;
# speech cut short cannot be put back.
QUIET_FOR = 1.0
# How long a line gets to START being read before `has_been_spoken` gives up
# on it. Generous against the hundred or so milliseconds a reader takes to
# answer an event, because the cost of being wrong is a sentence cut off.
STARTS_WITHIN = 1.5
# How often the listener finds the reader's sessions again, to follow a reader
# that has restarted or moved to another output device.
REOPEN = 10.0
# Peak meter values run from 0 to 1. A reader with nothing to say plays exact
# silence, so anything above this is sound.
LEVEL = 0.003

_ole32 = ctypes.windll.ole32
CLSCTX_ALL = 0x17
COINIT_APARTMENTTHREADED = 0x2
E_RENDER = 0
E_CONSOLE = 0
DEVICE_STATE_ACTIVE = 1
SESSION_EXPIRED = 2

CLSID_MM_DEVICE_ENUMERATOR = "{BCDE0395-E52F-467C-8E3D-C4579291692E}"
IID_IMM_DEVICE_ENUMERATOR = "{A95664D2-9614-4F35-A746-DE8DB63617E6}"
IID_IAUDIO_SESSION_MANAGER2 = "{77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F}"
IID_IAUDIO_SESSION_CONTROL2 = "{BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D}"
IID_IAUDIO_METER_INFORMATION = "{C02216F6-8C67-4B5B-9D00-D008E73E0064}"


def _call(com, index, argtypes, *args):
    """Call method `index` of `com`, its arguments typed by `argtypes`."""
    # c_long rather than HRESULT, so `Interface.call` checks the result and
    # raises ComError, an OSError, instead of ctypes raising first.
    com.call(index, ctypes.WINFUNCTYPE(c_long, c_void_p, *argtypes), *args)


def _out(com, index, argtypes=(), *args):
    """Call a method whose last argument returns an interface."""
    out = c_void_p()
    _call(com, index, [*argtypes, POINTER(c_void_p)], *args, byref(out))
    return Interface(out.value)


def _query(com, iid):
    """IUnknown::QueryInterface."""
    return _out(com, 0, [POINTER(Guid)], byref(guid(iid)))


def _activate(device, iid):
    """IMMDevice::Activate."""
    out = c_void_p()
    _call(device, 3,
          [POINTER(Guid), wintypes.DWORD, c_void_p, POINTER(c_void_p)],
          byref(guid(iid)), CLSCTX_ALL, None, byref(out))
    return Interface(out.value)


def _count(com, index, kind=wintypes.UINT):
    value = kind()
    _call(com, index, [POINTER(kind)], byref(value))
    return value.value


class Meter:
    """The loudest of a set of peak meters. Built and read on one thread."""

    def __init__(self, meters, held, source):
        self._meters = meters
        self._held = held
        # "reader" or "device", for the trace.
        self.source = source

    def peak(self):
        loudest = 0.0
        for meter in self._meters:
            value = c_float()
            try:
                _call(meter, 3, [POINTER(c_float)], byref(value))
            except OSError:
                # The session ended, as when the reader restarts.
                continue
            loudest = max(loudest, value.value)
        return loudest

    def close(self):
        for com in reversed(self._held):
            com.release()
        self._held = []
        self._meters = []


def _reader_meters(enumerator, held):
    """Peak meters for the reader's sessions on every active output device.

    Every device, not only the default: a reader can be set to speak through
    one of its own."""
    meters = []
    devices = _out(enumerator, 3, [c_int, wintypes.DWORD], E_RENDER,
                   DEVICE_STATE_ACTIVE)
    held.append(devices)
    for d in range(_count(devices, 3)):
        try:
            device = _out(devices, 4, [wintypes.UINT], d)
            held.append(device)
            manager = _activate(device, IID_IAUDIO_SESSION_MANAGER2)
            held.append(manager)
            sessions = _out(manager, 5)
            held.append(sessions)
            total = _count(sessions, 3, c_int)
        except OSError as exc:
            log(f"reader audio: device {d} unreadable: {exc}")
            continue
        for s in range(total):
            try:
                control = _out(sessions, 4, [c_int], s)
                held.append(control)
                if _count(control, 3, c_int) == SESSION_EXPIRED:
                    continue
                control2 = _query(control, IID_IAUDIO_SESSION_CONTROL2)
                held.append(control2)
                pid = _count(control2, 14, wintypes.DWORD)
            except OSError:
                continue
            if apps.process_name(pid) not in READER_PROCESSES:
                continue
            try:
                meter = _query(control, IID_IAUDIO_METER_INFORMATION)
            except OSError:
                continue
            held.append(meter)
            meters.append(meter)
    return meters


def open_meter(reader_only=False):
    """A meter on the reader's speech, or on the default output device if no
    reader session is found. None if the audio system cannot be read. Used
    only on the thread that opened it.

    `reader_only` returns None rather than the device instead. A step held
    until the machine as a whole is quiet is right for a demo recording, where
    whatever is playing would be on the recording too; it is wrong for a wait
    that has to end, because music playing in another app would hold it to its
    cap on a machine with no screen reader running at all."""
    _ole32.CoInitializeEx(None, COINIT_APARTMENTTHREADED)
    out = c_void_p()
    result = _ole32.CoCreateInstance(
        byref(guid(CLSID_MM_DEVICE_ENUMERATOR)), None, CLSCTX_ALL,
        byref(guid(IID_IMM_DEVICE_ENUMERATOR)), byref(out))
    if result != 0 or not out.value:
        log(f"reader audio: no device enumerator: 0x{result & 0xFFFFFFFF:08x}")
        return None
    enumerator = Interface(out.value)
    held = [enumerator]
    try:
        meters = _reader_meters(enumerator, held)
        if meters:
            return Meter(meters, held, "reader")
        if reader_only:
            Meter([], held, "").close()
            return None
        device = _out(enumerator, 4, [c_int, c_int], E_RENDER, E_CONSOLE)
        held.append(device)
        meter = _activate(device, IID_IAUDIO_METER_INFORMATION)
        held.append(meter)
        return Meter([meter], held, "device")
    except OSError as exc:
        log(f"reader audio: unreadable: {exc}")
        Meter([], held, "").close()
        return None


class Listener:
    """Notes when the reader last made a sound, from `start` to `stop`.

    `last_sound` starts at the moment listening began, so a listener that
    cannot read the audio system never hears anything and every wait becomes
    a plain pause of QUIET_FOR.
    """

    def __init__(self, opener=open_meter, clock=time.monotonic):
        self._opener = opener
        self._clock = clock
        self._stop = threading.Event()
        self._thread = None
        self.last_sound = clock()

    def start(self):
        self.last_sound = self._clock()
        self._thread = threading.Thread(target=self._listen,
                                        name="selfdrive-reader-audio",
                                        daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=2)
            self._thread = None

    def _listen(self):
        meter = None
        opened = None
        try:
            while not self._stop.is_set():
                now = self._clock()
                if opened is None or now - opened >= REOPEN:
                    if meter is not None:
                        meter.close()
                    meter = self._opener()
                    opened = now
                if meter is not None and meter.peak() > LEVEL:
                    self.last_sound = self._clock()
                self._stop.wait(POLL)
        except Exception as exc:
            log(f"reader audio: listening stopped: {type(exc).__name__}: {exc}")
        finally:
            if meter is not None:
                meter.close()


def wait_until_quiet(listener, since=None, check=None, clock=time.monotonic,
                     sleep=time.sleep):
    """`reader_wait.wait_until_quiet` with Windows' gap, `QUIET_FOR`."""
    return _wait(listener, QUIET_FOR, since=since, check=check, clock=clock,
                 sleep=sleep)


def has_been_spoken(listener, said_at, now):
    """True once a line handed to the reader at `said_at` has been read out:
    something was heard after it, and the reader has been quiet since.

    WAITING FOR SILENCE IS NOT ENOUGH ON ITS OWN. A reader takes a moment to
    start, so a wait that only asks "is it quiet?" is answered yes before the
    line has begun, which is exactly the mistake that leaves a sentence half
    said. Sound heard after `said_at` is what proves it started.

    A line that never starts is taken as finished after STARTS_WITHIN: no
    reader running, or one whose speech is off, would otherwise hold a caller
    until its cap on every poll for ever.
    """
    if listener.last_sound <= said_at:
        return now - said_at >= STARTS_WITHIN
    return now - listener.last_sound >= QUIET_FOR
