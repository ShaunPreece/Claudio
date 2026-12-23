"""Whether VoiceOver is making sound now, heard through a Core Audio process
tap on VoiceOver (macOS 14.2 and later).

`voiceover_audio`'s "output running" is no use for telling that VoiceOver
has stopped: once VoiceOver has spoken it stays running through silences of
10 seconds and more (DevTools/reader_output_probe.py). The tap's level is
zero within a tenth of a second of VoiceOver stopping, and between its
sentences (DevTools/voiceover_tap_probe.py).

  - NEEDS SYSTEM AUDIO RECORDING (Privacy and Security, Screen and System
    Audio Recording), which macOS asks for the first time a tap is made. So
    none is made until the user has agreed to Claudio's own explanation
    (`reader_audio_permission`); until then `sounding()` answers None.
  - A TAP MACOS HAS NOT ALLOWED RECORDS ZEROS rather than failing, the same as
    silence. So `sounding()` answers None, "cannot tell", until the tap has
    carried sound once, and a caller falls back to `voiceover_audio`.
  - THE TAP IS PRIVATE AND MUTES NOTHING: VoiceOver is heard as before.
  - READ THROUGH AN IOPROC ON A PRIVATE AGGREGATE DEVICE holding only the tap,
    never PortAudio, which lists devices once at start and would need
    restarting under the voice input's open microphone to see it.
  - STARTED BY THE FIRST QUESTION and stopped after `IDLE_S` with none, so it
    runs only while something is watching VoiceOver.
"""

import atexit
import ctypes
import ctypes.util
import threading
import time
import uuid

import numpy as np

import settings
from applog import log

from . import voiceover_audio as vo
from .core_audio import SYSTEM_OBJECT, read


# A block quieter than this is silence. VoiceOver's speech measured 0.04 to
# 0.13; a tap with nothing playing reads exactly 0.
SOUND_RMS = 0.0005
# How long after its last sound VoiceOver still counts as sounding: longer
# than the gaps between its words, measured at 0.05 to 0.11 s, so a phrase
# reads as one sound; shorter than the 0.2 s between its sentences.
_HOLD_S = 0.15
IDLE_S = 30.0
# How often the saved agreement is read again while it is not given: the
# question is asked every 50 ms while a line is being spoken.
_ALLOWED_RECHECK_S = 2.0

_CA = ctypes.CDLL(ctypes.util.find_library("CoreAudio"))


class _AudioBuffer(ctypes.Structure):
    _fields_ = [("channels", ctypes.c_uint32), ("size", ctypes.c_uint32),
                ("data", ctypes.c_void_p)]


class _AudioBufferList(ctypes.Structure):
    _fields_ = [("count", ctypes.c_uint32), ("buffers", _AudioBuffer * 1)]


_IOPROC = ctypes.CFUNCTYPE(
    ctypes.c_int32, ctypes.c_uint32, ctypes.c_void_p,
    ctypes.POINTER(_AudioBufferList), ctypes.c_void_p, ctypes.c_void_p,
    ctypes.c_void_p, ctypes.c_void_p)

_CA.AudioDeviceCreateIOProcID.argtypes = [
    ctypes.c_uint32, _IOPROC, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
_CA.AudioDeviceCreateIOProcID.restype = ctypes.c_int32
for _name in ("AudioDeviceStart", "AudioDeviceStop",
              "AudioDeviceDestroyIOProcID"):
    getattr(_CA, _name).argtypes = [ctypes.c_uint32, ctypes.c_void_p]
    getattr(_CA, _name).restype = ctypes.c_int32


def _key(constant):
    """PyObjC gives these keys as the C header's bytes; Core Audio crashes on
    a dictionary keyed by anything but strings."""
    return constant.decode() if isinstance(constant, bytes) else constant


class _NotListed(Exception):
    """Core Audio does not list VoiceOver, as it does not until VoiceOver
    first makes a sound."""


class _Tap:
    """One tap on one VoiceOver process, its aggregate device and IOProc."""

    def __init__(self, pid):
        import CoreAudio as ca
        from Foundation import NSDictionary

        self.pid = pid
        self.last_sound = 0.0
        self.carried_sound = False
        self._tap = self._device = self._proc_id = None
        # Kept referenced: Core Audio calls it for as long as the IOProc lives.
        self._proc = _IOPROC(self._on_audio)
        process = read(SYSTEM_OBJECT, vo.PID_TO_PROCESS,
                           ctypes.c_uint32, ctypes.c_int32(pid))
        if not process:
            raise _NotListed
        try:
            description = ca.CATapDescription.alloc()\
                .initStereoMixdownOfProcesses_([process])
            description.setPrivate_(True)
            status, self._tap = ca.AudioHardwareCreateProcessTap(description,
                                                                 None)
            if status:
                self._tap = None
                raise RuntimeError(f"creating the tap failed: {status}")
            settings = NSDictionary.dictionaryWithDictionary_({
                _key(ca.kAudioAggregateDeviceNameKey): "Claudio VoiceOver tap",
                _key(ca.kAudioAggregateDeviceUIDKey): str(uuid.uuid4()),
                _key(ca.kAudioAggregateDeviceIsPrivateKey): True,
                _key(ca.kAudioAggregateDeviceTapAutoStartKey): True,
                _key(ca.kAudioAggregateDeviceTapListKey): [
                    {_key(ca.kAudioSubTapUIDKey):
                     str(description.UUID().UUIDString())}],
            })
            status, self._device = ca.AudioHardwareCreateAggregateDevice(
                settings, None)
            if status:
                self._device = None
                raise RuntimeError(f"creating its device failed: {status}")
            proc_id = ctypes.c_void_p()
            status = _CA.AudioDeviceCreateIOProcID(
                self._device, self._proc, None, ctypes.byref(proc_id))
            if status:
                raise RuntimeError(f"adding its IOProc failed: {status}")
            self._proc_id = proc_id
            status = _CA.AudioDeviceStart(self._device, self._proc_id)
            if status:
                raise RuntimeError(f"starting it failed: {status}")
        except Exception:
            self.close()
            raise

    def _on_audio(self, _device, _now, data, _in_time, _out, _out_time,
                  _client):
        # Core Audio's IO thread: measure and return, nothing that can block.
        # So a failed measurement is skipped unlogged: logging can block, and
        # an exception must not escape into Core Audio.
        try:
            buffers = data.contents
            rms = 0.0
            first = ctypes.addressof(buffers.buffers)
            for index in range(buffers.count):
                buffer = _AudioBuffer.from_address(
                    first + index * ctypes.sizeof(_AudioBuffer))
                count = buffer.size // 4
                if not buffer.data or not count:
                    continue
                samples = np.ctypeslib.as_array(
                    ctypes.cast(buffer.data, ctypes.POINTER(ctypes.c_float)),
                    shape=(count,))
                rms = max(rms, float(np.sqrt(np.mean(samples * samples))))
            if rms >= SOUND_RMS:
                self.last_sound = time.monotonic()
                self.carried_sound = True
        except Exception:
            pass
        return 0

    def close(self):
        import CoreAudio as ca

        if self._device is not None and self._proc_id is not None:
            _CA.AudioDeviceStop(self._device, self._proc_id)
            _CA.AudioDeviceDestroyIOProcID(self._device, self._proc_id)
            self._proc_id = None
        if self._device is not None:
            ca.AudioHardwareDestroyAggregateDevice(self._device)
            self._device = None
        if self._tap is not None:
            ca.AudioHardwareDestroyProcessTap(self._tap)
            self._tap = None


_lock = threading.Lock()
_tap = None
_failed_pid = None
_asked_at = 0.0
_idle_watch = None
_allowed = False
_allowed_read_at = None


def _tap_allowed():
    """Whether the user has agreed to the tap. Read from the settings file,
    which the window that asked saved for every Claudio process; once agreed
    it stays agreed."""
    global _allowed, _allowed_read_at
    now = time.monotonic()
    if not _allowed and (_allowed_read_at is None
                         or now - _allowed_read_at >= _ALLOWED_RECHECK_S):
        _allowed_read_at = now
        _allowed = settings.READER_AUDIO_ALLOWED.get()
    return _allowed


def sounding():
    """True while VoiceOver is making sound, False while it is silent, None
    when the tap cannot tell: VoiceOver off, the tap not agreed to or not
    made, or no sound carried yet (see the module docstring)."""
    global _tap, _failed_pid, _asked_at
    pid = vo.voiceover_pid()
    with _lock:
        _asked_at = time.monotonic()
        if pid is None:
            _close_locked()
            return None
        if _tap is not None and _tap.pid != pid:
            _close_locked()
        if _tap is None:
            if pid == _failed_pid or not _tap_allowed():
                return None
            try:
                _tap = _Tap(pid)
            except _NotListed:
                # Not a failure: the next call tries again.
                return None
            except Exception as exc:
                _failed_pid = pid
                log(f"voice: no VoiceOver tap, using its output state: {exc}",
                    name="voice")
                return None
            log("voice: listening to VoiceOver through a tap", name="voice")
            _watch_idle()
            _close_at_exit()
        if not _tap.carried_sound:
            return None
        return time.monotonic() - _tap.last_sound <= _HOLD_S


def sounding_or(fallback):
    """`sounding()`, or `fallback()` where the tap cannot tell."""
    heard = sounding()
    return fallback() if heard is None else heard


def _watch_idle():
    global _idle_watch
    if _idle_watch is not None and _idle_watch.is_alive():
        return

    def watch():
        while True:
            time.sleep(IDLE_S / 3)
            with _lock:
                if _tap is None:
                    return
                if time.monotonic() - _asked_at >= IDLE_S:
                    _close_locked()
                    return

    _idle_watch = threading.Thread(target=watch, name="voiceover-tap-idle",
                                   daemon=True)
    _idle_watch.start()


_closes_at_exit = False


def _close_at_exit():
    """CLOSED BEFORE PYTHON SHUTS DOWN. Core Audio's IO thread goes on calling
    the IOProc, a Python callback, and one arriving during interpreter
    shutdown kills the process with SIGTRAP as it tries to take the GIL, so
    macOS reports the quit as unexpected."""
    global _closes_at_exit
    if _closes_at_exit:
        return
    _closes_at_exit = True

    def close():
        with _lock:
            _close_locked()

    atexit.register(close)


def _close_locked():
    global _tap
    if _tap is not None:
        try:
            _tap.close()
        except Exception as exc:
            log(f"voice: closing the VoiceOver tap: {exc}", name="voice")
        _tap = None
