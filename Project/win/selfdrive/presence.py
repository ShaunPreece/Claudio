"""Noticing that the person has come back to the machine.

The user's first keystroke or click after walking back in lands in whatever
Self Drive has brought to the front. This watches for that first real input so
the run can pause and say so.

Telling theirs from ours is settled structurally, never by timing:

  - INJECTED INPUT IS OURS. Windows flags everything `SendInput` produces, and
    native.py sends input by `SendInput` and nothing else.
  - A MODIFIER ON ITS OWN IS NEVER EVIDENCE: it does nothing to any app by
    itself. This is what lets the user press Claudio's chord, which answers
    Claude Code's permission questions (`voice/approvals.py`), one key at a
    time, however slowly, without pausing the run.
  - CLAUDIO'S CHORD IS OURS: when the final key arrives with Ctrl, Win and
    Shift all physically down. A key pressed with the chord incomplete went to
    the target, so it pauses.
  - SO IS ITS AUTO-REPEAT, which is swallowed rather than passed on. A chord
    held after it answers a step keeps repeating its final key, and the step
    forces the modifiers up before it injects (`native._clear_modifiers`), so
    each repeat would otherwise reach the target as a bare Enter or S and
    read as the user pressing it.

Mouse MOVEMENT is not watched (a nudged desk would pause the run); buttons and
the wheel are.

THE CALLBACK MUST RETURN ALMOST IMMEDIATELY. Windows silently removes a
low-level hook whose callback overruns `LowLevelHooksTimeout` (300 ms by
default): input keeps working and the watcher just stops watching. Short of
that, every key waits for the callback before any app sees it. So the
callback writes nothing to disk: its log lines are posted to its own thread
and written once the key has gone on.
"""

import ctypes
import ctypes.wintypes
import threading

from applog import log as _log
from selfdrive.channel import WATCH_FAILED


_user32 = ctypes.WinDLL("user32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14

WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
_KEY_DOWN = (WM_KEYDOWN, WM_SYSKEYDOWN)
_KEY_UP = (WM_KEYUP, WM_SYSKEYUP)

# Buttons and the wheel, but NOT WM_MOUSEMOVE. See the module docstring.
_MOUSE_ACTS = (0x0201, 0x0204, 0x0207, 0x020B, 0x020A, 0x020E)

# Set by Windows on anything SendInput produced. LOWER_IL is the same fact from
# a less privileged process; both mean "not a human finger".
LLKHF_INJECTED = 0x10
LLKHF_LOWER_IL_INJECTED = 0x02
LLMHF_INJECTED = 0x01
LLMHF_LOWER_IL_INJECTED = 0x02

VK_CONTROL = 0x11
VK_SHIFT = 0x10
VK_ESCAPE = 0x1B
VK_LWIN = 0x5B
VK_RWIN = 0x5C

# Everything that does nothing on its own. A low-level hook reports Ctrl as
# VK_LCONTROL or VK_RCONTROL, never the VK_CONTROL that GetAsyncKeyState
# answers for, so the left/right codes must be here.
_MODIFIERS = frozenset((
    VK_SHIFT, VK_CONTROL, 0x12,          # Shift, Ctrl, Alt
    VK_LWIN, VK_RWIN,
    0xA0, 0xA1,                          # LShift, RShift
    0xA2, 0xA3,                          # LCtrl, RCtrl
    0xA4, 0xA5,                          # LAlt, RAlt
    0x14, 0x90, 0x91,                    # Caps Lock, Num Lock, Scroll Lock
))

# What acts on a control rather than moving around or reading: Enter, Space,
# Backspace and Delete. Letters are not here, since a screen reader's reading
# mode takes them for its own quick navigation; typing into a field is seen
# by the field's value instead (`selfdrive.applies`).
_ACTING_KEYS = {0x0D: "Enter", 0x20: "Space", 0x08: "Backspace",
                0x2E: "Delete"}
_WHEEL = (0x020A, 0x020E)
_GA_ROOT = 2

_user32.GetForegroundWindow.restype = ctypes.wintypes.HWND
_user32.GetWindowThreadProcessId.argtypes = [
    ctypes.wintypes.HWND, ctypes.POINTER(ctypes.wintypes.DWORD)]
_user32.GetWindowThreadProcessId.restype = ctypes.wintypes.DWORD
_user32.WindowFromPoint.argtypes = [ctypes.wintypes.POINT]
_user32.WindowFromPoint.restype = ctypes.wintypes.HWND
_user32.GetAncestor.argtypes = [ctypes.wintypes.HWND, ctypes.c_uint]
_user32.GetAncestor.restype = ctypes.wintypes.HWND

_WM_QUIT = 0x0012
# Posted by the keyboard callback to its own thread, wParam the keys seen, so
# the "hook alive" line is written after the key is released, not while
# Windows holds it.
_WM_KEYS_SEEN = 0x8001


def key_label(vk):
    """A key as the log names it. Keys that type a character are not named:
    every key the user presses during a pause is logged, and naming them
    would record what they type, a take-over instruction or a password."""
    if (0x30 <= vk <= 0x5A or 0x60 <= vk <= 0x6F or 0xBA <= vk <= 0xC0
            or 0xDB <= vk <= 0xE2 or vk == 0x20):
        return "a character key"
    return f"key 0x{vk:02X}"


class _KbdLLHookStruct(ctypes.Structure):
    _fields_ = [
        ("vkCode", ctypes.wintypes.DWORD),
        ("scanCode", ctypes.wintypes.DWORD),
        ("flags", ctypes.wintypes.DWORD),
        ("time", ctypes.wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class _MsllHookStruct(ctypes.Structure):
    _fields_ = [
        ("pt", ctypes.wintypes.POINT),
        ("mouseData", ctypes.wintypes.DWORD),
        ("flags", ctypes.wintypes.DWORD),
        ("time", ctypes.wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


# LRESULT is pointer-sized.
_LRESULT = ctypes.wintypes.LPARAM

_HOOKPROC = ctypes.WINFUNCTYPE(
    _LRESULT, ctypes.c_int, ctypes.wintypes.WPARAM, ctypes.wintypes.LPARAM
)

# DECLARED, NOT LEFT TO THE DEFAULT 32 bit int. A truncated hook handle
# installs and can never be removed, and the same truncation through
# CallNextHookEx breaks the hook chain, taking the machine's keyboard down.
_user32.SetWindowsHookExW.argtypes = [
    ctypes.c_int, _HOOKPROC, ctypes.wintypes.HINSTANCE, ctypes.wintypes.DWORD]
_user32.SetWindowsHookExW.restype = ctypes.wintypes.HHOOK
_user32.UnhookWindowsHookEx.argtypes = [ctypes.wintypes.HHOOK]
_user32.UnhookWindowsHookEx.restype = ctypes.wintypes.BOOL
_user32.CallNextHookEx.argtypes = [
    ctypes.wintypes.HHOOK, ctypes.c_int,
    ctypes.wintypes.WPARAM, ctypes.wintypes.LPARAM]
_user32.CallNextHookEx.restype = _LRESULT
_user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
_user32.GetAsyncKeyState.restype = ctypes.c_short
_kernel32.GetModuleHandleW.argtypes = [ctypes.wintypes.LPCWSTR]
_kernel32.GetModuleHandleW.restype = ctypes.wintypes.HMODULE


PASS = "pass"
PAUSE = "pause"
SWALLOW = "swallow"


class KeyJudge:
    """Decides what each key event means: PASS, PAUSE or SWALLOW.

    No Windows calls of its own, so `tests/test_selfdrive_presence.py` can
    walk the rule without a human pressing keys.
    """

    def __init__(self):
        # The final key of the chord while it is still physically down.
        self._chord_key = None

    def down(self, vk, flags, chord_held):
        """One key-down. `chord_held()` is called only for a key worth
        judging, so injected keys and lone modifiers cost no system calls."""
        if flags & (LLKHF_INJECTED | LLKHF_LOWER_IL_INJECTED):
            return PASS
        if vk == self._chord_key:
            return SWALLOW
        if vk in _MODIFIERS:
            return PASS
        if chord_held():
            self._chord_key = vk
            return PASS
        self._chord_key = None
        return PAUSE

    def up(self, vk, flags):
        """One key-up. Only a real one ends the repeat: a step that injects
        the same key releases it while the finger is still down."""
        if (vk == self._chord_key
                and not flags & (LLKHF_INJECTED | LLKHF_LOWER_IL_INJECTED)):
            self._chord_key = None


def _pid_of(hwnd):
    pid = ctypes.wintypes.DWORD()
    _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def is_user_click(flags):
    """Whether one mouse event is the user's own. A screen reader's own click
    key (NVDA's numpad slash) is injected, so only a physical click counts."""
    return not flags & (LLMHF_INJECTED | LLMHF_LOWER_IL_INJECTED)


def _chord_held():
    """Whether Ctrl, Win and Shift are all physically down right now.

    Asked when the final key arrives rather than tracked across events: a
    missed key-up would leave a tracked modifier stuck down for ever.
    """
    down = lambda vk: _user32.GetAsyncKeyState(vk) & 0x8000
    return bool(
        down(VK_CONTROL) and down(VK_SHIFT)
        and (down(VK_LWIN) or down(VK_RWIN))
    )


class Watcher:
    """Calls back once when the user touches the keyboard or mouse for real.

    ONCE, then disarmed until `rearm`: somebody who has started typing
    produces a dozen more keys while the pause is being announced.

    The hooks and their message pump live on one dedicated thread: a low-level
    hook delivers to the thread that installed it.
    """

    def __init__(self, on_user_input, watch_keys=True):
        # on_user_input(what: str), "keyboard" or "mouse", on its own thread.
        self._on_user_input = on_user_input
        # False for a drive where the user presses keys in the target as part
        # of the task: only clicks pause it, and Claudio's own Stop ends it.
        self._watch_keys = watch_keys
        self._keys = KeyJudge()
        self._armed = threading.Event()
        self._armed.set()
        # Every key-down the hook was handed, logged, so "never saw the keys"
        # can be told from "judged them wrongly".
        self._keys_seen = 0
        self._thread_id = None
        self._ready = threading.Event()
        self._error = None
        # HELD AS ATTRIBUTES: nothing else refers to the trampolines, and one
        # collected frees the code Windows is about to call.
        self._kbd_proc = _HOOKPROC(self._on_key)
        self._mouse_proc = _HOOKPROC(self._on_mouse)
        self._thread = threading.Thread(
            target=self._run, name="selfdrive-presence", daemon=True
        )
        # The process of the window being driven, set by the run. The user's
        # input to it is noted whether or not the watcher is armed, for
        # `take_input`.
        self.target_pid = None
        self._acted = []
        self._touched = False
        # True while the user fills in a field (`Run.your_turn`): their keys
        # and clicks are the turn itself, and only Escape pauses.
        self._turn = False

    def start(self):
        """Install the hooks. Raises RuntimeError if they could not be set."""
        self._thread.start()
        self._ready.wait()
        if self._error is not None:
            raise RuntimeError(self._error)

    def stop(self):
        if self._thread_id is not None:
            _log(f"presence: stopping, {self._keys_seen} key events seen in all")
            _user32.PostThreadMessageW(self._thread_id, _WM_QUIT, 0, 0)
            self._thread_id = None

    def rearm(self):
        """Watch again, after a pause has been dealt with."""
        _log("presence: rearmed")
        self._armed.set()

    def disarm(self):
        """Stop reporting until rearmed. Used while the run is already paused,
        so the keys that answer the pause do not re-trigger it."""
        _log("presence: disarmed")
        self._armed.clear()

    def turn(self, on):
        """Let the user's keys and clicks through without pausing, for their
        turn in a field, Escape excepted. Escape is swallowed in a turn, so
        it pauses the drive without also closing a dialog or clearing a
        field in the app."""
        _log(f"presence: the user's turn {'starts' if on else 'ends'}")
        self._turn = on

    def take_input(self):
        """(what acted on the target, whether anything reached it at all)
        since this was last asked. What acted is a list of names, "Enter"
        or "a click"; reading and moving around only touch it."""
        acted, self._acted = self._acted, []
        touched, self._touched = self._touched, False
        return acted, touched

    def _note(self, pid, acted):
        if pid and pid == self.target_pid:
            self._touched = True
            if acted:
                self._acted.append(acted)

    def _note_click(self, point, acted):
        """Off the hook thread: WindowFromPoint can wait on the window under
        the pointer."""
        window = _user32.WindowFromPoint(point)
        root = _user32.GetAncestor(window, _GA_ROOT) if window else None
        self._note(_pid_of(root) if root else 0, acted)

    # ---- hook thread -----------------------------------------------------

    def _fire(self, what, detail=""):
        if not self._armed.is_set():
            # Logged: a disarmed watcher looks healthy from outside.
            _log(f"presence: real {what} input{detail} IGNORED, watcher is "
                 f"disarmed")
            return
        # Cleared here, so the next key of a burst cannot get in.
        self._armed.clear()
        # Off the hook thread: everything after this is slower than a hook
        # callback is allowed to be.
        threading.Thread(target=self._deliver, args=(what, detail),
                         name="selfdrive-presence-fire", daemon=True).start()

    def _deliver(self, what, detail):
        _log(f"presence: real {what} input{detail}, pausing")
        try:
            self._on_user_input(what)
        except Exception as exc:
            _log(f"presence: pause callback raised {type(exc).__name__}: {exc}")

    def _on_key(self, code, wparam, lparam):
        if code >= 0:
            info = ctypes.cast(lparam, ctypes.POINTER(_KbdLLHookStruct)).contents
            if wparam in _KEY_DOWN:
                self._keys_seen += 1
                if self._keys_seen == 1 or self._keys_seen % 200 == 0:
                    _user32.PostThreadMessageW(self._thread_id, _WM_KEYS_SEEN,
                                               self._keys_seen, 0)
                verdict = self._keys.down(info.vkCode, info.flags, _chord_held)
                if verdict is SWALLOW:
                    # Not passed down the chain, so nothing after this hook,
                    # the target included, ever sees the repeat.
                    return 1
                if verdict is PAUSE and self.target_pid is not None:
                    # Two quick calls that send no messages, so the key is
                    # not held up.
                    self._note(_pid_of(_user32.GetForegroundWindow()),
                               _ACTING_KEYS.get(info.vkCode))
                if verdict is PAUSE and self._turn:
                    if info.vkCode != VK_ESCAPE:
                        return _user32.CallNextHookEx(None, code, wparam,
                                                      lparam)
                    self._fire("keyboard", " (Escape, in the user's turn)")
                    return 1
                if verdict is PAUSE:
                    # The scan code and flags tell a physical keyboard from
                    # a device or driver that types without being marked
                    # injected.
                    self._fire("keyboard",
                               f" ({key_label(info.vkCode)}, scan "
                               f"0x{info.scanCode:02X}, flags "
                               f"0x{info.flags:02X})")
            elif wparam in _KEY_UP:
                # Always passed on: a swallowed key-up leaves the key down
                # in Windows' own key state.
                self._keys.up(info.vkCode, info.flags)
        return _user32.CallNextHookEx(None, code, wparam, lparam)

    def _on_mouse(self, code, wparam, lparam):
        if code >= 0 and wparam in _MOUSE_ACTS:
            info = ctypes.cast(lparam, ctypes.POINTER(_MsllHookStruct)).contents
            if is_user_click(info.flags):
                if self.target_pid is not None:
                    point = ctypes.wintypes.POINT(info.pt.x, info.pt.y)
                    threading.Thread(
                        target=self._note_click,
                        args=(point, None if wparam in _WHEEL else "a click"),
                        name="selfdrive-presence-click", daemon=True).start()
                if not self._turn:
                    self._fire("mouse")
        return _user32.CallNextHookEx(None, code, wparam, lparam)

    def _run(self):
        # `start` waits on `_ready`, so it is set on every path out, an
        # unexpected error included.
        try:
            self._watch()
        except Exception as exc:
            _log(f"presence: the hooks failed: {type(exc).__name__}: {exc}")
            self._error = WATCH_FAILED
        finally:
            self._ready.set()

    def _watch(self):
        self._thread_id = _kernel32.GetCurrentThreadId()
        module = _kernel32.GetModuleHandleW(None)
        kbd = (_user32.SetWindowsHookExW(
            WH_KEYBOARD_LL, self._kbd_proc, module, 0)
            if self._watch_keys else None)
        mouse = _user32.SetWindowsHookExW(
            WH_MOUSE_LL, self._mouse_proc, module, 0)
        if (self._watch_keys and not kbd) or not mouse:
            if kbd:
                _user32.UnhookWindowsHookEx(kbd)
            if mouse:
                _user32.UnhookWindowsHookEx(mouse)
            self._error = (
                "Windows would not let Self Drive watch for your keyboard and "
                "mouse, so it cannot tell when you come back to the machine."
            )
            return
        _log("presence: keyboard and mouse hooks installed" if kbd else
             "presence: mouse hook installed, the user's keys do not pause")
        self._ready.set()
        try:
            msg = ctypes.wintypes.MSG()
            while _user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == _WM_KEYS_SEEN:
                    _log(f"presence: hook alive, {msg.wParam} key events seen")
        finally:
            if kbd:
                _user32.UnhookWindowsHookEx(kbd)
            _user32.UnhookWindowsHookEx(mouse)
