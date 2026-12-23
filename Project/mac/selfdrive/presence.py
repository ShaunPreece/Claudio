"""Noticing that the user has come back to the Mac: the counterpart of
`win/selfdrive/presence.py`, whose rules this follows.

  - THE DRIVE'S OWN EVENTS CARRY `keyboard.STAMP`, read back here from
    kCGEventSourceUserData (DevTools/selfdrive_mac_input.py --stamp). An
    event without it is the user's, except one kind: VoiceOver takes arrow
    keys and posts them again without the stamp, so a key from VoiceOver's
    process is the drive's when the drive has just posted that key
    (`keyboard.claim_echo`).
  - A MODIFIER ON ITS OWN IS NEVER EVIDENCE, so the approval chord can be
    pressed a key at a time.
  - THE APPROVAL CHORD IS OURS: a key arriving with Control, Command and
    Shift all down, its auto-repeat included. Its flags travel with the
    event, so nothing is tracked between events.
  - MOUSE MOVEMENT IS NOT WATCHED (a nudged desk would pause the run);
    buttons and the wheel are.

A listen-only event tap AT THE HARDWARE (HID) LEVEL, which Accessibility
allows. Not the session level: VoiceOver keeps the keys its Quick Nav
uses (arrows, and single letters outside a text field) before they reach a
session tap, so a user navigating with VoiceOver would never pause the
drive (DevTools/key_tap_level_probe.py). macOS turns a tap off when its
callback is slow, and says so with a TapDisabled event; it is turned
straight back on.
"""

import threading

import Quartz

from applog import log as _log
from mac import voiceover_audio
from selfdrive.channel import WATCH_FAILED

from . import keyboard


_CHORD = (Quartz.kCGEventFlagMaskControl | Quartz.kCGEventFlagMaskCommand
          | Quartz.kCGEventFlagMaskShift)
_KEYS = (Quartz.kCGEventKeyDown,)
_POINTER = (Quartz.kCGEventLeftMouseDown, Quartz.kCGEventRightMouseDown,
            Quartz.kCGEventOtherMouseDown, Quartz.kCGEventScrollWheel)
_DISABLED = (Quartz.kCGEventTapDisabledByTimeout,
             Quartz.kCGEventTapDisabledByUserInput)

PASS, PAUSE = "pass", "pause"

# What acts on a control rather than moving around or reading, by key code:
# Return, keypad Enter, Space, Delete and forward Delete. Letters are not
# here, since VoiceOver's Quick Nav takes them; typing into a field is seen by
# the field's value instead (`selfdrive.applies`).
_ACTING_KEYS = {36: "Return", 76: "Enter", 49: "Space", 51: "Delete",
                117: "Forward Delete"}
_WHEEL = (Quartz.kCGEventScrollWheel,)
_ESCAPE = 53


def judge_key(stamp, flags, echoed):
    """PASS or PAUSE for one key-down. Key-downs only: a modifier alone
    arrives as FlagsChanged, which is not watched. `echoed()` says whether
    the key is VoiceOver's copy of one the drive posted, and is asked last,
    as it uses that posting up."""
    if stamp == keyboard.STAMP:
        return PASS
    if flags & _CHORD == _CHORD:
        return PASS
    if echoed():
        return PASS
    return PAUSE


class Watcher:
    """Calls back once when the user touches the keyboard or mouse for real,
    then stays quiet until `rearm`. The tap and its run loop live on a
    thread of their own."""

    def __init__(self, on_user_input, watch_keys=True):
        self._on_user_input = on_user_input
        self._watch_keys = watch_keys
        self._armed = threading.Event()
        self._armed.set()
        self._keys_seen = 0
        self._ready = threading.Event()
        self._error = None
        self._loop = None
        self._tap = None
        self._thread = threading.Thread(target=self._run,
                                        name="selfdrive-presence",
                                        daemon=True)
        # The process of the app being driven, set by the run. The user's
        # input to it is noted whether or not the watcher is armed, for
        # `take_input`.
        self.target_pid = None
        self._acted = []
        self._touched = False
        # True during the user's turn in a field (`Run.your_turn`).
        self._turn = False

    def start(self):
        """Raises RuntimeError when macOS will not let it watch."""
        self._thread.start()
        self._ready.wait()
        if self._error is not None:
            raise RuntimeError(self._error)

    def stop(self):
        if self._loop is not None:
            _log(f"presence: stopping, {self._keys_seen} key events seen in "
                 f"all")
            Quartz.CFRunLoopStop(self._loop)
            self._loop = None

    def rearm(self):
        _log("presence: rearmed")
        self._armed.set()

    def disarm(self):
        _log("presence: disarmed")
        self._armed.clear()

    def turn(self, on):
        """Let the user's keys and clicks through without pausing, for their
        turn in a field, Escape excepted. Unlike Windows, Escape still
        reaches the app: a listen-only tap cannot hold an event back."""
        _log(f"presence: the user's turn {'starts' if on else 'ends'}")
        self._turn = on

    def take_input(self):
        """(what acted on the target, whether anything reached it at all)
        since this was last asked, as on Windows."""
        acted, self._acted = self._acted, []
        touched, self._touched = self._touched, False
        return acted, touched

    def _note(self, acted):
        """Off the tap's thread. AN HID-LEVEL EVENT HAS NO TARGET PROCESS
        yet, so the app in front is asked, a moment after the event, by
        which time a click has brought its app forward. Asked on the main
        thread, or the input is credited to the app that was in front before
        (`foreground.front_window`)."""
        from mac import foreground, main_thread

        try:
            front = main_thread.on_main(foreground.front_window)
        except TimeoutError as exc:
            _log(f"presence: input not credited to an app: {exc}")
            return
        if front is not None and front[1] == self.target_pid:
            self._touched = True
            if acted:
                self._acted.append(acted)

    # ---- the tap's thread ------------------------------------------------

    def _fire(self, what):
        if not self._armed.is_set():
            _log(f"presence: real {what} input IGNORED, watcher is disarmed")
            return
        self._armed.clear()
        threading.Thread(target=self._deliver, args=(what,),
                         name="selfdrive-presence-fire", daemon=True).start()

    def _deliver(self, what):
        _log(f"presence: real {what} input, pausing")
        try:
            self._on_user_input(what)
        except Exception as exc:
            _log(f"presence: pause callback raised {type(exc).__name__}: {exc}")

    def _on_event(self, _proxy, kind, event, _refcon):
        if kind in _DISABLED:
            _log("presence: macOS turned the tap off, turning it back on")
            Quartz.CGEventTapEnable(self._tap, True)
            return event
        stamp = Quartz.CGEventGetIntegerValueField(
            event, Quartz.kCGEventSourceUserData)
        if self.target_pid is not None and stamp != keyboard.STAMP:
            acted = (_ACTING_KEYS.get(Quartz.CGEventGetIntegerValueField(
                event, Quartz.kCGKeyboardEventKeycode)) if kind in _KEYS
                else None if kind in _WHEEL else "a click")
            threading.Thread(target=self._note, args=(acted,),
                             name="selfdrive-presence-note",
                             daemon=True).start()
        if kind in _KEYS:
            self._keys_seen += 1
            if self._keys_seen == 1 or self._keys_seen % 200 == 0:
                _log(f"presence: tap alive, {self._keys_seen} key events seen")
            if judge_key(stamp, Quartz.CGEventGetFlags(event),
                         lambda: self._echoed(event)) is PAUSE and (
                    not self._turn or Quartz.CGEventGetIntegerValueField(
                        event, Quartz.kCGKeyboardEventKeycode) == _ESCAPE):
                self._fire("keyboard")
        elif (kind in _POINTER and stamp != keyboard.STAMP
              and not self._turn):
            self._fire("mouse")
        return event

    @staticmethod
    def _echoed(event):
        pid = Quartz.CGEventGetIntegerValueField(
            event, Quartz.kCGEventSourceUnixProcessID)
        return pid == voiceover_audio.voiceover_pid() and keyboard.claim_echo(
            Quartz.CGEventGetIntegerValueField(
                event, Quartz.kCGKeyboardEventKeycode))

    def _run(self):
        # `start` waits on `_ready`, so it is set on every path out, an
        # unexpected error included.
        try:
            self._watch()
        except Exception as exc:
            _log(f"presence: the tap failed: {type(exc).__name__}: {exc}")
            self._error = WATCH_FAILED
        finally:
            self._ready.set()

    def _watch(self):
        mask = 0
        for kind in _POINTER + (_KEYS if self._watch_keys else ()):
            mask |= Quartz.CGEventMaskBit(kind)
        self._tap = Quartz.CGEventTapCreate(
            Quartz.kCGHIDEventTap, Quartz.kCGHeadInsertEventTap,
            Quartz.kCGEventTapOptionListenOnly, mask, self._on_event, None)
        # Accessibility lets a process listen to input as well, and Self
        # Drive cannot run without it, so Input Monitoring is never asked for.
        if self._tap is None:
            self._error = (
                "macOS would not let Self Drive watch for your keyboard and "
                "mouse, so it cannot tell when you come back. Allow Claudio "
                "under Accessibility in Privacy and Security settings.")
            return
        source = Quartz.CFMachPortCreateRunLoopSource(None, self._tap, 0)
        self._loop = Quartz.CFRunLoopGetCurrent()
        Quartz.CFRunLoopAddSource(self._loop, source,
                                  Quartz.kCFRunLoopCommonModes)
        Quartz.CGEventTapEnable(self._tap, True)
        _log("presence: keyboard and mouse tap installed" if self._watch_keys
             else "presence: mouse tap installed, the user's keys do not "
                  "pause")
        self._ready.set()
        try:
            Quartz.CFRunLoopRun()
        finally:
            Quartz.CGEventTapEnable(self._tap, False)
            Quartz.CFMachPortInvalidate(self._tap)
