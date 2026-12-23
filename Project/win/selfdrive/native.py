"""Driving a real window with real keystrokes and a real mouse.

  - `SendInput` AND NOTHING ELSE. `keybd_event` and `mouse_event` are built on
    it, so they cannot succeed where it fails, and `PostMessage` carries no
    modifier state and is dead on XAML. A key accepted and ignored means the
    target runs at a higher integrity level, not that another API would work.
  - EVIDENCE, NOT SUCCESS. `SendInput` returning its count says only that the
    API took the events. Whether the application acted is judged separately,
    and where nothing can tell, the answer is "no evidence" rather than a guess.
  - A CLICK GOES WHERE A COORDINATE SAYS. A coordinate wrong by a row lands on a
    different control, so the window under the point is checked before sending,
    and a click is never retried. A drag carries that risk at both ends, plus a
    held button that must come back up whatever else goes wrong.
"""

import contextlib
import ctypes
import math
import os
import time
from ctypes import wintypes
from dataclasses import replace

import win32api
import win32con
import win32gui
import win32process

from applog import log as _log
from selfdrive import keys
from selfdrive.channel import (
    INTERRUPTED,
    LEFT_FRONT,
    LOST_FOCUS,
    MOST_PRESSES,
    MOVED,
    NO_CHANGE,
    NO_EVIDENCE,
    NOT_SENT,
    READER,
    REDREW,
    ActionResult,
    ChannelError,
)
from selfdrive.names import opening_item
from spoken import spoken_list

from . import apps, capture, clipboard, tray, uia
from .desktop import DesktopChannel
from .windows import gui_thread_info, in_front, owned_by, pids_inside


_user32 = ctypes.WinDLL("user32", use_last_error=True)

# How long a tray icon's click is given to show the app's window before its
# menu is tried, and how long the menu's Open item is given. An app that
# ignores the click shows nothing at all, so the first wait is spent in full
# on every such app.
_TRAY_PRESS_WAIT = 4.0
_TRAY_WAIT = 10.0
# How long to look for a menu the click itself put up.
_MENU_ALREADY_UP = 0.3

# How long to wait for a window to come forward. The change is not
# synchronous, so an immediate read reports the OLD window.
_FOREGROUND_TIMEOUT = 1.5
_POLL = 0.03
# How long a window that arrived must keep the front to count (`_slips_back`).
# Picked, not measured.
_FOREGROUND_SETTLE = 0.5

# How long to let a target work through the input just sent to it, and how
# long it must sit unchanged to count as finished. See `_drain`.
_DRAIN_TIMEOUT = 8.0
_QUIET_FOR = 0.15

# How long to keep watching the screen after a pointer gesture that appears to
# have done nothing; abandoned the moment anything changes. Bounded by what is
# worth waiting for, not by the slowest app (seven seconds measured): the next
# step either way is to look.
_SETTLE_FOR = 3.0
_SETTLE_POLL = 0.25
# How long a closed window's app is given to put another window in front.
_REPLACED_WITHIN = 1.0

# The pointer arrives before a click or a scroll, and the spot is read once it
# stops changing, so a hover highlight is part of the "before" reading rather
# than mistaken for the gesture's effect. A first pause covers the app noticing
# the pointer at all; the cap bounds a spot that never settles, such as video.
_HOVER_FIRST = 0.1
_HOVER_POLL = 0.08
_HOVER_FOR = 0.6

# How long to keep asking where focus is after a key press. `_drain` cannot
# cover it: in a browser its witness never moves, and the key passes through
# the screen reader's hook first.
_FOCUS_SETTLE = 0.6

# The same, after a press, for a menu or dialog to open and take focus. In
# Hydra a menu, a dialog and a move to another pane all take focus before the
# first check; the budget is for slower apps. Longer than for a key because it
# is paid in full only by a press that moves focus nowhere, and a press is one
# step rather than one of a run. The trace records how long each wait took.
_PRESS_FOCUS_SETTLE = 1.5

# The gap between the two pictures that tell a still window from one changing
# by itself, before a key. Shorter than a video frame at 30 per second, and a
# blinking caret is below what `capture.moved` counts.
_STILL_GAP = 0.05

# Once focus has landed on the control just pressed, how much longer to wait
# for a menu or dialog to take it. Calculator and Hydra focus every button
# they press, so without this each press waited out `_PRESS_FOCUS_SETTLE`. A
# guess: the trace logs when each wait ended.
_PRESSED_GRACE = 0.3

# A drag travels in steps, EACH ITS OWN SendInput with real time after it.
# Chromium, WebView2, Electron and CEF sample the pointer, so a jump reads as a
# click at the destination, and one batch of moves carries a single timestamp
# and can be coalesced to its last position. The pause is per step, so a long
# drag takes longer rather than moving faster.
_DRAG_PIXELS_PER_STEP = 12
_DRAG_MIN_STEPS = 12
_DRAG_MAX_STEPS = 48
_DRAG_STEP_PAUSE = 0.012

# Still at each end with the button down: the press must be seen at the origin
# before the pointer leaves, and a drop target decides whether to accept while
# the pointer hovers over it.
_DRAG_HOLD = 0.15

# Above this many characters, paste rather than type. LOW BECAUSE A SCREEN
# READER ECHOES EVERY TYPED CHARACTER, burying the next announcement; a paste is
# one echo. Not zero, because some fields reject a paste.
_CLIPBOARD_OVER = 30

# Typing waits for each character to show in the field before the next (see
# `_type_paced`). A field that never shows one costs `_KEY_ARRIVAL` once, and
# the rest go `_KEY_GAP` apart, as they do where nothing can be read: a guess
# at a busy target's pace, which nothing confirms.
_KEY_ARRIVAL = 1.0
_KEY_GAP = 0.02
_KEY_POLL = 0.005

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
_MAPVK_VK_TO_VSC_EX = 4

# The navigation cluster between the main block and the number pad. A real
# keyboard sends these with the extended flag, and that flag is the ONLY thing
# that tells them from the number-pad keys with Num Lock off. Without it a
# screen reader's keyboard hook reads Down as numpad 2, a review command in
# NVDA's desktop layout, and swallows it. They are listed by hand because
# MapVirtualKey answers with the number-pad scan code and no extended prefix.
_EXTENDED_KEYS = frozenset({
    win32con.VK_UP, win32con.VK_DOWN, win32con.VK_LEFT, win32con.VK_RIGHT,
    win32con.VK_HOME, win32con.VK_END, win32con.VK_PRIOR, win32con.VK_NEXT,
    win32con.VK_INSERT, win32con.VK_DELETE,
})
INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_WHEEL = 0x0800
# Coordinates are normalised over the VIRTUAL desktop. Without VIRTUALDESK a
# point on a second monitor is folded back onto the first.
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_VIRTUALDESK = 0x4000
_ABSOLUTE_RANGE = 65535
_MOVE = MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK

_BUTTONS = {
    "left": (0x0002, 0x0004),
    "right": (0x0008, 0x0010),
    "middle": (0x0020, 0x0040),
}


def _button_flags(button):
    """The flags that press and release what the user calls `button`.

    SENDINPUT TAKES PHYSICAL BUTTONS, and Windows swaps left and right after
    it when the user has switched the primary button, as for a real mouse."""
    if win32api.GetSystemMetrics(win32con.SM_SWAPBUTTON):
        button = {"left": "right", "right": "left"}.get(button, button)
    return _BUTTONS[button]


# One notch of the wheel, as Windows counts it.
_WHEEL_DELTA = 120

# GetAncestor(GA_ROOT). See `_point_on`.
_GA_ROOT = 2
_GW_OWNER = 4

# Keys that can be named in a chord. Single characters are looked up through
# VkKeyScan instead, so the user's own layout decides.
_NAMED_KEYS = {
    "enter": win32con.VK_RETURN, "return": win32con.VK_RETURN,
    "tab": win32con.VK_TAB, "escape": win32con.VK_ESCAPE, "esc": win32con.VK_ESCAPE,
    "space": win32con.VK_SPACE, "backspace": win32con.VK_BACK,
    "delete": win32con.VK_DELETE, "del": win32con.VK_DELETE,
    "insert": win32con.VK_INSERT, "home": win32con.VK_HOME, "end": win32con.VK_END,
    "pageup": win32con.VK_PRIOR, "pagedown": win32con.VK_NEXT,
    "pgup": win32con.VK_PRIOR, "pgdn": win32con.VK_NEXT,
    "prior": win32con.VK_PRIOR, "next": win32con.VK_NEXT,
    "up": win32con.VK_UP, "down": win32con.VK_DOWN,
    "left": win32con.VK_LEFT, "right": win32con.VK_RIGHT,
    "apps": win32con.VK_APPS, "menu": win32con.VK_APPS,
}
_NAMED_KEYS.update({f"f{n}": getattr(win32con, f"VK_F{n}") for n in range(1, 13)})

_VK_OEM_PLUS = 0xBB
# Unassigned. Pressed inside the foreground Alt tap: see `_force_foreground`.
_VK_MENU_MASK = 0xE8
# VkKeyScan's high byte: Ctrl and Alt, which together are AltGr.
_NEEDS_ALTGR = 0x600

_MODIFIERS = {
    "ctrl": win32con.VK_CONTROL, "control": win32con.VK_CONTROL,
    "alt": win32con.VK_MENU, "shift": win32con.VK_SHIFT,
    "win": win32con.VK_LWIN, "windows": win32con.VK_LWIN,
}

# A screen reader's reading mode passes a chord with one of these through.
_PASSED_THROUGH = {win32con.VK_CONTROL, win32con.VK_MENU, win32con.VK_LWIN}
_ARROWS = {win32con.VK_LEFT, win32con.VK_UP, win32con.VK_RIGHT,
           win32con.VK_DOWN}


def _reader_may_take(mods, vk):
    """Whether a screen reader's reading mode would take this key for its own
    navigation: an arrow, a letter or a digit with no Ctrl, Alt or Windows."""
    if _PASSED_THROUGH.intersection(mods):
        return False
    return vk in _ARROWS or _is_quick_nav(vk)


def _is_quick_nav(vk):
    """A letter or a digit, which a reading mode takes as quick navigation
    (with Shift, the same backwards)."""
    return ord("0") <= vk <= ord("9") or ord("A") <= vk <= ord("Z")


class _KeyboardInput(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class _MouseInput(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_long),
        ("dy", ctypes.c_long),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class _InputUnion(ctypes.Union):
    # Padded to the size of the largest member, so sizeof(INPUT) matches what
    # SendInput expects whichever member is filled in.
    _fields_ = [("ki", _KeyboardInput), ("mi", _MouseInput),
                ("_pad", ctypes.c_ubyte * 32)]


class _Input(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wintypes.DWORD), ("u", _InputUnion)]


def _focus_changed(before, after):
    """Whether a key did something focus can show: moved it, or changed
    anything `Focus.state` covers on the control that has it."""
    return after is not None and (
        not after.same_control(before) or after.state() != before.state())


# Controls that take arrows and letters themselves: on these a screen reader
# switches to focus mode and passes the key on, so a key that changed
# nothing was not taken by its reading mode.
_OWN_KEYS = {"edit", "combo box", "list item", "tree item", "data item",
             "slider", "spinner", "tab item", "menu item", "radio button"}


# Focused controls that never take typed text. Lists and trees are left out:
# typing a name into one jumps to the item, which is a real use. "menu" is in:
# an open menu with nothing selected runs the item each letter is the access
# key of.
_TAKES_NO_TEXT = {"button", "toggle button", "split button", "checkbox",
                  "radio button", "link", "menu", "menu item", "tab item",
                  "slider", "image", "menu bar", "title bar", "progress bar"}


def _field_dropped(before, after, text):
    """Whether the focused field plainly holds less than was just typed.

    Typing cannot leave a field holding fewer characters than were sent, so a
    shorter value is proof they were eaten: a field that re-selects its own
    contents between keystrokes has each character replace the one before, and
    eight characters typed into Hydra's command search leave only the last
    one.

    A FIELD READING EMPTY IS NOT EVIDENCE. A control with no value pattern,
    such as a multiline editor, reads as empty however much it holds, so only
    a field holding something can be judged. Focus moving during the typing
    rules it out too: whatever took the keys, the field is no longer the
    place to put them.

    ONLY A FIELD THAT WAS EMPTY BEFORE THE TYPING. The repair selects all and
    pastes, which in a field that already held text erases it: in a Notepad
    document that has lost the end of a phrase, it erases every line.
    """
    return (before is not None and before.length == 0
            and after is not None and after.same_control(before)
            and 0 < after.length < len(text))


def _paste_missed(before, after):
    """Whether a paste certainly did not arrive: the field reports its value
    and still reads exactly as it did before.

    Only a field with a value pattern can say so: one without reads as empty
    whatever it holds (see `_field_dropped`). A paste that lands while another
    program has the clipboard open pastes nothing, and `clipboard.Borrowed`
    waits out only the readers that answer at once, so a slow paste can still
    meet the clipboard service's later read.
    """
    return (before is not None and before.value is not None
            and after is not None and after.same_control(before)
            and after.state() == before.state())


def _reads_alike(before, after):
    """Whether two focus readings say exactly the same thing.

    A NEW RUNTIME ID IS NOT ALWAYS A NEW CONTROL: Notepad's editor can answer
    with a different id after a key that changes nothing. It may also be a
    real move between two controls that read alike, so a reading like this
    is evidence of neither.
    """
    return (after.describe() == before.describe()
            and after.length == before.length)


def _witness(hwnd):
    """The cheap signature of what the target looks like right now.

    `GetGUIThreadInfo` gives focus and the caret in one call with no UI
    Automation, cheap enough for every keystroke. It is blind to WinUI and
    browsers, which keep Win32 focus on one child and draw their own caret, so
    an unchanged reading means NO EVIDENCE, never "nothing happened".
    """
    thread_id, _ = win32process.GetWindowThreadProcessId(hwnd)
    info = gui_thread_info(thread_id)
    if info is None:
        return None
    return (
        info.hwndFocus, info.hwndCaret,
        info.rcCaret.left, info.rcCaret.top,
        win32gui.GetWindowText(hwnd),
    )


def _behind(hwnd):
    """Why a window that opened is not the one in front, for the result.

    Windows denies the foreground to a process the user has not just used, so
    an app asked to open something while another app is in front puts its
    window BEHIND that one. Everything that works on "the window in front"
    then works on the wrong window, so the result has to say so and name the
    handle to use instead.
    """
    front = win32gui.GetForegroundWindow()
    name = win32gui.GetWindowText(front) if front and front != hwnd else ""
    where = f"{name} is still in front" if name else "it did not come forward"
    return (f"but {where}. Windows refused it the foreground. Call "
            f"list_targets and work on it by its own key, not as the window "
            f"in front")


def _is_popup_of(window, target):
    """Is `window` a popup the target itself put up, such as an open dropdown?

    CHROMIUM DRAWS AN OPEN <select> LIST AS ITS OWN UNTITLED TOP-LEVEL WINDOW,
    which the click guard would otherwise refuse as a stranger covering the
    target. Two ways to recognise one, because a browser and an app hosting
    WebView2 differ:

      - Its OWNER chain leads into the target. A popup is owned by the window
        that opened it, which may be the frame or a child inside it.
      - It is a captionless popup from a process that has a window inside the
        target. WebView2 content runs in msedgewebview2.exe, not the host's
        process, and its popups are not reliably owned by the host frame.

    Captionless is required in the second case so that a second window of the
    same browser, which shares the process, is still refused.
    """
    if not window:
        return False
    if owned_by(window, target):
        return True
    style = win32gui.GetWindowLong(window, win32con.GWL_STYLE)
    if not style & win32con.WS_POPUP or \
            (style & win32con.WS_CAPTION) == win32con.WS_CAPTION:
        return False
    _, popup_pid = win32process.GetWindowThreadProcessId(window)
    return popup_pid in pids_inside(target)


# Window classes with no title of their own that a click can land on, named
# as the user would name them. The taskbar is the one a drive meets: a control
# scrolled to the bottom of a maximised window sits under it.
_COVER_NAMES = {
    "Shell_TrayWnd": "The taskbar",
    "Shell_SecondaryTrayWnd": "The taskbar",
    "NotifyIconOverflowWindow": "The hidden icons tray",
    "TopLevelWindowForOverflowXamlIsland": "The hidden icons tray",
}


def _covering(window, title):
    """What to call the window on top of a point, for a refused click.

    A WINDOW WITH NO TITLE STILL HAS TO BE NAMED. Reporting the empty title
    leaves "would have landed on .", which says nothing and reads as a fault
    in the tool rather than in the aim.
    """
    if not window:
        return "Something with no window of its own"
    if title:
        return title
    try:
        name = win32gui.GetClassName(window)
    except win32gui.error:
        return "A window that has since gone"
    return _COVER_NAMES.get(name, f"An unnamed window of class {name}")


def _window_facts(window):
    """Class, style and owner of a window, for the trace of a refused click."""
    if not window:
        return "no window"
    try:
        return (f"class {win32gui.GetClassName(window)}, style "
                f"0x{win32gui.GetWindowLong(window, win32con.GWL_STYLE) & 0xFFFFFFFF:08x}, "
                f"owner {_user32.GetWindow(window, _GW_OWNER)}, pid "
                f"{win32process.GetWindowThreadProcessId(window)[1]}")
    except win32gui.error:
        return "window gone"


def _drain(hwnd):
    """Wait for the target to finish acting on what was just sent to it.

    SENDINPUT RETURNS BEFORE ANYTHING HAPPENS: it queues events and the
    application drains them in its own time. Without a wait, the next step is
    announced over this one, and the evidence check reads a window that has
    not changed yet.

    `WaitForInputIdle` DOES NOT WAIT: measured answering in under 10 ms with
    input plainly pending. So this watches the window until it goes QUIET.
    """
    start = time.monotonic()
    last = _witness(hwnd)
    changed = False
    stable_since = time.monotonic()
    while time.monotonic() - start < _DRAIN_TIMEOUT:
        time.sleep(_POLL)
        now = _witness(hwnd)
        if now != last:
            last = now
            changed = True
            stable_since = time.monotonic()
            continue
        if time.monotonic() - stable_since >= _QUIET_FOR:
            return changed
    _log(f"drain: still busy after {_DRAIN_TIMEOUT}s, carrying on")
    return changed


def _closed(hwnd, what, pid=None):
    """The answer for a step that closed the target, or None if it is still
    there. Without it, Alt+F4 reports only where focus goes next, in
    another app. A window of the same app in front in its place becomes the
    target, as a document's window does once its dialog closes, or a drive
    left on the closed window refuses every step after it."""
    if win32gui.IsWindow(hwnd):
        return None
    _log(f"{what}: the window closed")
    deadline = time.monotonic() + _REPLACED_WITHIN
    while pid:
        front = _safe(win32gui.GetForegroundWindow)
        if front and front != hwnd and _pid_of(front) == pid and (
                win32gui.GetWindowText(front)):
            opened = DesktopChannel._target_of(front)
            _log(f"{what}: {opened.name!r} in front in its place")
            return ActionResult(
                True, MOVED, f"{what}, and the window closed. {opened.name} is "
                f"in front in its place, and is now the target.",
                opened=opened)
        if time.monotonic() >= deadline:
            break
        time.sleep(_SETTLE_POLL)
    return ActionResult(True, MOVED, f"{what}, and the window closed.")


def _safe(call, *args):
    """`call(*args)`, or None where Windows refuses: a handle can close
    between being found and being asked about."""
    try:
        return call(*args)
    except Exception:  # noqa: BLE001 - pywintypes.error and OSError alike
        return None


def _pid_of(hwnd):
    found = _safe(win32process.GetWindowThreadProcessId, hwnd)
    return found[1] if found else None


def _app_windows(pid):
    """The process's visible top-level windows that no other window owns: its
    documents and main windows, never its dialogs, which belong to the
    window that opened them (`in_front`)."""
    found = set()
    if not pid:
        return found

    def visit(hwnd, _):
        if (win32gui.IsWindowVisible(hwnd)
                and not win32gui.GetWindow(hwnd, win32con.GW_OWNER)
                and _pid_of(hwnd) == pid):
            found.add(hwnd)

    _safe(win32gui.EnumWindows, visit, None)
    return found


def _with_opened(result, hwnd, pid, before):
    """`result`, unless the step opened a window of the same app that is now
    in front: Ctrl+N's new document, which has the keyboard while a drive
    left on the old window acts there. That window becomes the target. A
    dialog is not taken: it is owned by its window, which stays the target.
    """
    if result.opened is not None or not pid:
        return result
    front = _safe(win32gui.GetForegroundWindow)
    if (not front or front == hwnd or front in before
            or front not in _app_windows(pid)):
        return result
    opened = DesktopChannel._target_of(front)
    _log(f"{result.detail}: opened {opened.name!r} in front")
    # `action` goes: the new window is the answer, and `detail` says so.
    return replace(
        result.noted(f"It opened {opened.name}, which is in front and is now "
                     f"the target."),
        landed=True, evidence=MOVED, action=None, opened=opened)


def _still_picture(hwnd):
    """A picture of the window to compare with once a key has been sent, or
    None when there is no point: it cannot be photographed, or it is
    changing by itself, such as a video playing, where a redraw after the
    key would prove nothing."""
    first = capture.fingerprint(hwnd)
    if first is None:
        return None
    time.sleep(_STILL_GAP)
    second = capture.fingerprint(hwnd)
    if capture.moved(first, second) is not False:
        return None
    return second


def _wait_for_paste(hwnd, focus_before):
    """Wait until a paste has visibly been read, and say whether it was.

    The clipboard cannot be put back until then, or the target pastes the
    user's own clipboard. A Win32 control shows it in the witness. WINUI AND
    BROWSERS NEVER MOVE THE WITNESS, so the focused field's own value is
    watched as well: watching the witness alone waits out the whole
    `_DRAIN_TIMEOUT` on a Hydra search box the text has already reached.
    """
    deadline = time.monotonic() + _DRAIN_TIMEOUT
    before = _witness(hwnd)
    while time.monotonic() < deadline:
        time.sleep(_POLL)
        if _witness(hwnd) != before:
            return True
        if focus_before is not None and _focus_changed(focus_before,
                                                       uia.focus_in()):
            return True
    return False


# Left and right separately: GetAsyncKeyState answers for VK_CONTROL either
# way, but a key-up has to name the side that is actually down.
_MODIFIER_NAMES = {
    win32con.VK_LCONTROL: "Ctrl", win32con.VK_RCONTROL: "Ctrl",
    win32con.VK_LSHIFT: "Shift", win32con.VK_RSHIFT: "Shift",
    win32con.VK_LMENU: "Alt", win32con.VK_RMENU: "Alt",
    win32con.VK_LWIN: "Windows", win32con.VK_RWIN: "Windows",
}

# How long a finger is given to come off a modifier. A real release lands in a
# few tens of milliseconds, so this is nearly always free.
_MODIFIERS_UP_WITHIN = 0.5


def _modifiers_down():
    """The modifier keys Windows believes are down, as (key code, name)."""
    return [(vk, name) for vk, name in _MODIFIER_NAMES.items()
            if win32api.GetAsyncKeyState(vk) & 0x8000]


def _clear_modifiers():
    """Wait for every modifier to come up before input is injected, force up
    any that will not, and name those that had to be forced.

    A MODIFIER STILL DOWN TURNS WHATEVER IS INJECTED INTO A CHORD: typed text
    arrives as a run of chords, and a Ctrl+A among them selects the field so
    that each later letter replaces it, and an Escape held with Ctrl and
    Shift is bound to nothing, so the step reads as having no effect. It is
    intermittent because it is a race with a finger.

    FORCING IS THE LAST RESORT, since it costs the user a chord they are part
    way through, such as Claudio's own (`voice/approvals.py`). Hence the wait
    first.
    """
    deadline = time.monotonic() + _MODIFIERS_UP_WITHIN
    while _modifiers_down() and time.monotonic() < deadline:
        time.sleep(_POLL)
    down = _modifiers_down()
    if not down:
        return ()
    _send([_key_event(vk, flags=KEYEVENTF_KEYUP) for vk, _name in down])
    names = tuple(sorted({name for _vk, name in down}))
    _log(f"modifiers: {', '.join(names)} still down after "
         f"{_MODIFIERS_UP_WITHIN}s, forced up")
    return names


def _noting_held(result, held):
    """Add the modifiers that had to be forced up to a step's report, and
    warn the user of them.

    A modifier held through a step is either a chord the user has not let go
    of, which changes what the app received, or a key stuck down, which is
    doing the same to every other application on the machine.
    """
    if not held:
        return result
    named = f"{spoken_list(held)} {'was' if len(held) == 1 else 'were'}"
    return result.noted(
        f"{named} still held down when this was sent, and had to be released "
        f"first. The user has been told.",
        f"{named} held down, and had to be released before that step.")


# Told to the user, because the clipboard still holds what was typed, which
# can be a password, and what they had copied is gone.
_CLIPBOARD_KEPT = ("Another program was holding the clipboard afterwards, so "
                   "the user's clipboard could not be put back and now holds "
                   "the typed text. The user has been told.")
_CLIPBOARD_KEPT_WARNING = ("Another program was holding the clipboard, so what "
                           "you had copied could not be put back. The "
                           "clipboard now holds the typed text.")


def _send(inputs, what="the keystrokes"):
    """Hand a batch to SendInput, and report how many it took. `what` names
    the input in the refusal."""
    if not inputs:
        return 0
    array = (_Input * len(inputs))(*inputs)
    sent = _user32.SendInput(len(inputs), ctypes.byref(array),
                             ctypes.sizeof(_Input))
    if sent != len(inputs):
        raise ChannelError(
            f"Windows refused {what}. This usually means the window "
            "runs with higher privileges than Claudio."
        )
    return sent


def tap_ctrl():
    """Press and release Ctrl, which is stop-speech on every screen reader.
    Used only where a reader offers no API for it."""
    _send([
        _key_event(win32con.VK_CONTROL),
        _key_event(win32con.VK_CONTROL, flags=KEYEVENTF_KEYUP),
    ])


def _key_event(vk, scan=0, flags=0):
    """One keyboard INPUT record, shaped like a physical key.

    A virtual-key event carries its real scan code and, where a keyboard would
    set it, the extended flag, because keyboard hooks read both. A Unicode event
    keeps the character it was given in `scan`.
    """
    if not flags & KEYEVENTF_UNICODE:
        mapped = _user32.MapVirtualKeyW(vk, _MAPVK_VK_TO_VSC_EX)
        scan = mapped & 0xFF
        if vk in _EXTENDED_KEYS or mapped >> 8 == 0xE0:
            flags |= KEYEVENTF_EXTENDEDKEY
    event = _Input()
    event.type = INPUT_KEYBOARD
    event.ki = _KeyboardInput(vk, scan, flags, 0, None)
    return event


# Between the batches of a spaced chord, as a finger leaves between keys.
# WinUI apps (Windows 11 Notepad) ignore Alt+F4 when Alt and F4 arrive in one
# SendInput batch, though Alt+F and Ctrl+W reach the same window that way and
# classic Win32 windows close on it. The length is a guess at a keyboard's
# shortest, not a measured threshold.
_SPACED_CHORD_GAP = 0.05


def _press_batches(mods, vk):
    """One press of `vk` with `mods` held, as the SendInput batches it is sent
    in. One batch, except Alt with a function key, which is spaced.

    ONE BATCH IS THE DEFAULT. Sent key by key with gaps and a screen reader's
    keyboard hook running, a letter reaches WinUI 3 as VK_PACKET and fires no
    accelerator; sent atomically, Ctrl+Shift+letter fires one.
    """
    down = [_key_event(m) for m in mods]
    press = [_key_event(vk)]
    up = [_key_event(vk, flags=KEYEVENTF_KEYUP)]
    up.extend(_key_event(m, flags=KEYEVENTF_KEYUP) for m in reversed(mods))
    if win32con.VK_MENU in mods and win32con.VK_F1 <= vk <= win32con.VK_F24:
        return [down, press, up]
    return [down + press + up]


def _send_press(batches):
    """Send one press's batches with `_SPACED_CHORD_GAP` between them.

    The last batch holds the key-ups, so it is sent even when one before it
    is refused: Alt left down turns every key the user presses into a chord.
    """
    try:
        for i, batch in enumerate(batches):
            if i:
                time.sleep(_SPACED_CHORD_GAP)
            _send(batch)
    except ChannelError:
        if len(batches) > 1:
            # The first refusal is the one raised; a second, from the same
            # window, adds nothing to it.
            with contextlib.suppress(ChannelError):
                _send(batches[-1])
        raise


def _control_chord(letter):
    """Control held down over one letter, as the four events a keyboard
    would send: the editing keys the clipboard path needs."""
    return [
        _key_event(win32con.VK_CONTROL),
        _key_event(ord(letter)),
        _key_event(ord(letter), flags=KEYEVENTF_KEYUP),
        _key_event(win32con.VK_CONTROL, flags=KEYEVENTF_KEYUP),
    ]


def _unicode_events(text):
    """Key down and up for each character, injected as Unicode so it arrives
    whatever keyboard layout is active.

    ONE EVENT PER UTF-16 UNIT, NOT PER CHARACTER. The field is 16 bits, so a
    character outside the basic plane, an emoji for instance, goes as its two
    surrogates, which Windows delivers as the pair a real keyboard would.
    """
    units = text.encode("utf-16-le")
    events = []
    for offset in range(0, len(units), 2):
        unit = int.from_bytes(units[offset:offset + 2], "little")
        events.append(_key_event(0, unit, KEYEVENTF_UNICODE))
        events.append(_key_event(0, unit, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP))
    return events


def _type_paced(text):
    """Send `text` a character at a time, each once the focused field shows
    the one before.

    NEVER AS ONE BATCH. A Unicode key's character reaches the target only as
    it works through its queue, and a target busy mid-batch garbles what
    queued meanwhile: Notepad, busy after a space, can turn "Alpha beta 123
    xyz." into "Alpha aaaa ........", or drop every character after the
    space. A target that has shown a character has taken it, so the next
    cannot be confused with it.

    A CHARACTER THAT NEVER SHOWS IS NOT SENT AGAIN STRAIGHT AWAY. Some fields
    take keys without their value ever changing, and a resend there doubles
    the character. The next character is the probe instead: if it shows, the
    field is live and the missing one was dropped (Notepad drops one now and
    then, with no modifier down), so `_put_back` repairs the order. If the
    probe does not show either, the rest go `_KEY_GAP` apart unwatched.
    """
    shown = uia.focused_text()
    # (character, the field's value before it) for one sent but never shown.
    missing = None
    for place, character in enumerate(text):
        _send(_unicode_events(character))
        if shown is None:
            time.sleep(_KEY_GAP)
            continue
        before = shown
        shown = _shown_after(before)
        if missing is not None:
            shown = _put_back(*missing, character, shown)
            missing = None
            if shown is None:
                _log(f"typing: no sign of {character!r} either; the rest go "
                     f"{_KEY_GAP}s apart")
            continue
        if shown is None:
            held = ", ".join(name for _vk, name in _modifiers_down()) or "none"
            focus = uia.focus_in()
            where = focus.describe() if focus is not None else "unreadable"
            _log(f"typing: no sign of {character!r} (character {place + 1} "
                 f"of {len(text)}) in the field within {_KEY_ARRIVAL}s; the "
                 f"field holds {len(before)} characters (modifiers down: "
                 f"{held}, focus: {where})")
            missing = (character, before)
            shown = before


def _put_back(missing, before, probe, now):
    """Repair the field after `missing` never showed and `probe` was typed
    after it, given the field's value `before` the missing one and `now`.
    Return the field's value afterwards, or None if it cannot be read.

    Judged by how much the field grew: by two, the missing one was only slow;
    by one, a single character landed, and which one it was decides the
    repair. Anything else (a field that completes or reformats as it is typed
    into) is left alone, since no repair can be told to be right."""
    if now is None:
        return None
    grew = len(now) - len(before)
    if grew != 1:
        return now
    # Not strict: `now` is one character longer, and no difference within
    # `before` means the new character is at its end.
    at = next((i for i, (a, b) in enumerate(zip(now, before, strict=False))
               if a != b),
              len(before))
    landed = now[at]
    if missing == probe:
        _log(f"typing: one of two {missing!r} landed; typing it again")
        _send(_unicode_events(missing))
        return _shown_after(now)
    if landed == probe:
        _log(f"typing: {missing!r} was dropped and {probe!r} landed in its "
             f"place; deleting it and typing both again")
        _send([_key_event(win32con.VK_BACK),
               _key_event(win32con.VK_BACK, flags=KEYEVENTF_KEYUP)])
        now = _shown_after(now)
        if now is None:
            return None
        for character in (missing, probe):
            _send(_unicode_events(character))
            now = _shown_after(now)
            if now is None:
                return None
        return now
    if landed == missing:
        _log(f"typing: {missing!r} arrived late and {probe!r} has not; "
             f"typing {probe!r} again")
        _send(_unicode_events(probe))
        return _shown_after(now)
    return now


def _shown_after(before):
    """The focused field's value once it reads differently from `before`, or
    None if it does not within `_KEY_ARRIVAL`."""
    start = time.monotonic()
    while time.monotonic() - start < _KEY_ARRIVAL:
        now = uia.focused_text()
        if now != before:
            return now
        time.sleep(_KEY_POLL)
    return None


def _mouse_event(flags, x=0, y=0, data=0):
    event = _Input()
    event.type = INPUT_MOUSE
    event.mi = _MouseInput(x, y, data, flags, 0, None)
    return event


def _absolute(screen_x, screen_y):
    """A screen point as the 0 to 65535 pair SendInput wants.

    The virtual desktop's origin is subtracted first: it is negative whenever a
    monitor sits above or to the left of the primary one.
    """
    left = win32api.GetSystemMetrics(win32con.SM_XVIRTUALSCREEN)
    top = win32api.GetSystemMetrics(win32con.SM_YVIRTUALSCREEN)
    width = max(1, win32api.GetSystemMetrics(win32con.SM_CXVIRTUALSCREEN) - 1)
    height = max(1, win32api.GetSystemMetrics(win32con.SM_CYVIRTUALSCREEN) - 1)
    return (int(round((screen_x - left) * _ABSOLUTE_RANGE / width)),
            int(round((screen_y - top) * _ABSOLUTE_RANGE / height)))


def _drag_path(start, end):
    """The screen points a drag travels through, landing exactly on `end`.

    Pure, so a check can assert there are several points and that the last is
    the destination.
    """
    distance = math.hypot(end[0] - start[0], end[1] - start[1])
    steps = int(max(_DRAG_MIN_STEPS,
                    min(_DRAG_MAX_STEPS, distance / _DRAG_PIXELS_PER_STEP)))
    return [
        (int(round(start[0] + (end[0] - start[0]) * n / steps)),
         int(round(start[1] + (end[1] - start[1]) * n / steps)))
        for n in range(1, steps + 1)
    ]


def parse_key(key):
    """'ctrl+shift+s' into the modifier keys and the key itself, as
    (modifier key codes, key code), read by `selfdrive.keys.read`. A
    modifier may be the key itself: 'ctrl', 'alt+shift'. Raises ChannelError
    for a key it cannot read."""
    mods, name = keys.read(key, _MODIFIERS)
    if name == "+" and mods:
        # CTRL+PLUS IS THE =/+ KEY WITH CTRL, the chord apps bind. Through
        # VkKeyScan it gains Shift, and Notepad ignores Ctrl+Shift+=.
        return mods, _VK_OEM_PLUS
    if name in _NAMED_KEYS:
        return mods, _NAMED_KEYS[name]
    if name in _MODIFIERS:
        # A modifier as the key itself: Ctrl alone stops a screen reader's
        # speech, Alt alone reaches the menu bar, Alt+Shift switches the
        # input language.
        return mods, _MODIFIERS[name]
    if len(name) == 1:
        scan = win32api.VkKeyScan(name)
        if scan == -1:
            raise ChannelError(f"{name} is not on this keyboard layout.")
        if scan & _NEEDS_ALTGR:
            raise ChannelError(
                f"{name} needs AltGr on this keyboard layout, so it "
                f"cannot be part of a chord. Send it on its own.")
        vk = scan & 0xFF
        if scan & 0x100 and win32con.VK_SHIFT not in mods:
            mods = mods + [win32con.VK_SHIFT]
        return mods, vk
    raise ChannelError(
        f"{key} is not a key this channel knows. Name a key by its "
        f"character, such as ctrl+, or ctrl+/, or by a name such as "
        f"enter, escape, space, pagedown, delete, up or f5.")


class NativeChannel(DesktopChannel):
    """Real keystrokes and real clicks into a real window."""

    name = "keyboard and mouse"
    acts = True

    def launch(self, path):
        """Start an application and wait for its window, which can take
        seconds and is announced by nothing."""
        before = set(apps._visible_windows())
        try:
            apps.start(path)
        except OSError as exc:
            raise ChannelError(f"Windows would not start it: {exc}")
        hwnd = apps.wait_for_new_window(before)
        if hwnd is None:
            return ActionResult(
                None, NO_EVIDENCE,
                "it was started, but no new window appeared in "
                f"{apps.WINDOW_WAIT} seconds"
            )
        _log(f"launch: new window {hwnd} {win32gui.GetWindowText(hwnd)!r}")
        opened = self._target_of(hwnd)
        # The app is started by the shell, not by the window in front, so
        # Windows can open it behind, where it hears none of the steps that
        # follow. Brought forward here, as the drive's next steps act on it.
        try:
            self.focus(opened)
        except ChannelError as exc:
            _log(f"launch: not brought forward: {exc}")
        return ActionResult(
            True, MOVED, f"opened {win32gui.GetWindowText(hwnd)}",
            opened=opened
        )

    def launch_url(self, url):
        """Open a web address in the default browser and wait for its window."""
        before = apps.window_titles()
        was_front = win32gui.GetForegroundWindow()
        try:
            apps.open_address(url)
        except (OSError, ValueError) as exc:
            raise ChannelError(f"Windows would not open that address: {exc}")
        shown = apps.wait_for_shown_window(before, was_front)
        if shown is None:
            return ActionResult(
                None, NO_EVIDENCE,
                "the address was handed to the browser, but no window came "
                f"forward in {apps.WINDOW_WAIT} seconds"
            )
        _log(f"launch_url: {url} -> {shown.hwnd} "
             f"{win32gui.GetWindowText(shown.hwnd)!r} "
             f"{'in front' if shown.in_front else 'behind'}")
        # THE ADDRESS, NOT THE WINDOW TITLE, which is still "Untitled" or a tab
        # count before the page loads and reads as the wrong page opening.
        detail = f"opened {url} in the browser"
        if not shown.in_front:
            detail += f", {_behind(shown.hwnd)}"
        return ActionResult(True, MOVED, detail,
                            opened=self._target_of(shown.hwnd))

    def open_from_tray(self, label):
        """Open a running app's window from its tray icon, with the tray left
        closed: the icon's click first, then its context menu's Open item for
        an app that does not answer a plain click (see `tray`)."""
        shell = tray.shell_pid()
        before = apps.window_titles()
        was_front = win32gui.GetForegroundWindow()
        try:
            tray.press(label)
        except (uia.UiaError, OSError) as exc:
            raise ChannelError(str(exc))
        shown = apps.wait_for_shown_window(before, was_front,
                                           timeout=_TRAY_PRESS_WAIT,
                                           ignore_pid=shell)
        if shown is not None:
            return self._opened_from_tray(label, shown, "from its tray icon")
        return self._open_through_tray_menu(label, shell, before, was_front)

    def _open_through_tray_menu(self, label, shell, before, was_front):
        # Some apps answer a click with their menu, so one may be up already.
        menu = tray.wait_for_menu(shell, timeout=_MENU_ALREADY_UP)
        if menu is None:
            try:
                tray.ask_for_menu(label)
            except (uia.UiaError, OSError) as exc:
                return self._tray_miss(label, f"and its menu could not be asked "
                                              f"for: {exc}")
            menu = tray.wait_for_menu(shell)
        if menu is None:
            return self._tray_miss(label, "and it put up no menu either")
        try:
            names = tray.menu_items(menu)
        except (uia.UiaError, OSError):
            names = []
        item = opening_item(names, label)
        if item is None:
            self._close_menu()
            offered = ", ".join(names) or "nothing that could be read"
            return self._tray_miss(label, f"and its tray menu has no Open or Show "
                                          f"item. It offers: {offered}")
        try:
            tray.choose(menu, item)
        except (uia.UiaError, OSError) as exc:
            self._close_menu()
            return self._tray_miss(label, f"and {item} in its tray menu could not "
                                          f"be chosen: {exc}")
        shown = apps.wait_for_shown_window(before, was_front,
                                           timeout=_TRAY_WAIT, ignore_pid=shell)
        if shown is None:
            return self._tray_miss(label, f"and choosing {item} in its tray menu "
                                          f"brought none forward either")
        return self._opened_from_tray(label, shown,
                                      f"through {item} in its tray menu")

    def _opened_from_tray(self, label, shown, how):
        title = win32gui.GetWindowText(shown.hwnd)
        _log(f"open_from_tray: {label!r} -> {shown.hwnd} {title!r} {how} "
             f"{'in front' if shown.in_front else 'behind'}")
        detail = f"opened {title} {how}"
        if not shown.in_front:
            detail += f", {_behind(shown.hwnd)}"
        return ActionResult(True, MOVED, detail,
                            opened=self._target_of(shown.hwnd))

    @staticmethod
    def _tray_miss(label, why):
        _log(f"open_from_tray: {label!r} missed, {why}")
        return ActionResult(
            None, NO_EVIDENCE,
            f"pressed the {label} tray icon, but no window came forward, {why}. "
            f"Do not try again: tell the user, who can open it from the tray "
            f"themselves"
        )

    @staticmethod
    def _close_menu():
        """Escape, to the menu that holds the keyboard while it is open."""
        _send([_key_event(win32con.VK_ESCAPE),
               _key_event(win32con.VK_ESCAPE, flags=KEYEVENTF_KEYUP)])

    def activate(self, target, index):
        """Press the numbered element from the last reading."""
        hwnd = self._require_focus(target)
        pid = _pid_of(hwnd)
        windows_before = _app_windows(pid)
        return _with_opened(self._activate(hwnd, index, pid), hwnd, pid,
                            windows_before)

    def _activate(self, hwnd, index, pid):
        expect = self._expected(hwnd, index)
        before = _witness(hwnd)
        # The dialog is read because pressing a button is how most dialogs
        # open and close, and `_moved` can only report that by comparing the
        # dialog before with the one after.
        focus_before = uia.focus_in(dialog=True)
        try:
            what, landed = uia.act_on(hwnd, index, expect=expect)
        except uia.UiaError as exc:
            raise ChannelError(str(exc))
        if landed is not None:
            # THE CONTROL ITSELF ANSWERED, which beats the Win32 witness that a
            # web application never moves. No `_drain`: nothing was injected,
            # and `act_on` has already waited on the control's own state.
            _log(f"activate: {what}")
            return ActionResult(landed, MOVED if landed else NO_CHANGE, what)
        _drain(hwnd)
        return self._press_verdict(hwnd, before, focus_before, expect, what,
                                   pid=pid)

    def _press_verdict(self, hwnd, before, focus_before, pressed, what,
                       pid=None):
        """Judge a press the control could not answer for itself. `pid` is
        the target's process, for `_closed`.

        A BUTTON HAS NO STATE TO READ BACK, and WinUI and browsers never move
        the Win32 witness, so a menu or a dialog the press opened goes unseen
        by it. Both take keyboard focus as they open, which UIA does see.
        Focus arriving on the `pressed` control itself is not counted, and does
        not end the wait: some frameworks focus a control as it is invoked
        (Hydra does), so a menu it opens can take focus second. It IS
        reported, since a Tab sent next starts from there.
        """
        if focus_before is None:
            return self._verdict(hwnd, before, what)
        started = time.monotonic()
        after = self._settled_focus(
            focus_before, _PRESS_FOCUS_SETTLE,
            ignore=lambda focus: focus.is_on(pressed),
            grace=_PRESSED_GRACE)
        closed = _closed(hwnd, what, pid)
        if closed is not None:
            return closed
        if after is None:
            return self._verdict(hwnd, before, what)
        _log(f"{what}: focus {focus_before.describe()} -> "
             f"{after.describe()} after {time.monotonic() - started:.2f}s")
        if after.same_control(focus_before) or _reads_alike(focus_before, after):
            return self._verdict(hwnd, before, what)
        if not after.is_on(pressed):
            entered = (after.container is not None
                       and after.container != focus_before.container)
            return ActionResult(
                True, MOVED,
                self._moved(hwnd, what, after.describe(with_container=entered),
                            focus_before.dialog))
        return self._verdict(hwnd, before, what, after.describe())

    def set_field(self, target, index, text):
        """Put text into the numbered field without typing it."""
        hwnd = self._require_focus(target)
        expect = self._expected(hwnd, index)
        before = _witness(hwnd)
        try:
            what, landed = uia.act_on(hwnd, index, text=text, expect=expect)
        except uia.UiaError as exc:
            raise ChannelError(str(exc))
        if landed:
            # The field read back what was put in: see `uia._read_back`.
            return ActionResult(True, MOVED, what)
        _drain(hwnd)
        return self._verdict(hwnd, before, what)

    def focus_field(self, target, index):
        hwnd = self._require_focus(target)
        expect = self._expected(hwnd, index)
        try:
            what = uia.focus_on(hwnd, index, expect=expect)
        except uia.UiaError as exc:
            raise ChannelError(str(exc))
        deadline = time.monotonic() + _SETTLE_FOR
        while True:
            now = uia.focus_in()
            if now is not None and (expect is None or now.is_on(expect)):
                return ActionResult(True, MOVED, f"focus is in {what}.")
            if time.monotonic() >= deadline:
                return ActionResult(False, NO_CHANGE,
                                    f"{what} would not take focus.")
            time.sleep(_SETTLE_POLL)

    def is_front(self, target):
        answer = super().is_front(target)
        _log(f"is_front({target.key} {self.title_of(target)!r}) -> {answer}")
        return answer

    def refocus(self, target, focus):
        try:
            return uia.refocus(self._hwnd(target), focus)
        except (ChannelError, uia.UiaError, OSError) as exc:
            _log(f"refocus: {type(exc).__name__}: {exc}")
            return False

    def focus(self, target):
        """Bring the window forward, or report that it already was.

        ALREADY IN FRONT IS A SUCCESS. Reported as a failure, a run talks
        itself out of continuing.
        """
        hwnd = self._hwnd(target)
        front = win32gui.GetForegroundWindow()
        _log(f"focus: want {hwnd} {win32gui.GetWindowText(hwnd)!r}, "
             f"front is {front} {win32gui.GetWindowText(front)!r}")
        # A dialog of its own in front is left there: forcing the owner forward
        # would put the frame over a dialog that is waiting for an answer.
        if in_front(hwnd):
            return ActionResult(True, MOVED, "It was already at the front.")
        if bring_forward(hwnd, holds_front=in_front):
            return ActionResult(True, MOVED, "It is now at the front.")
        # No "active even if not foreground" consolation: injected keys follow
        # the SYSTEM foreground, so the next step would refuse anyway.
        return ActionResult(
            False, NO_CHANGE,
            "Windows would not bring it forward. Something modal may be holding "
            "the foreground."
        )

    def type_text(self, target, text):
        hwnd = self._require_focus(target)
        pid = _pid_of(hwnd)
        if not text:
            return ActionResult(False, NOT_SENT, "There was nothing to type.")
        focus_before = uia.focus_in(dialog=True)
        # Text sent to a button is lost and sounds the Windows error tone,
        # and its letters can fire the window's access keys. Focus unreadable
        # is let through: some apps report none for a field that takes text.
        if focus_before is not None and focus_before.role in _TAKES_NO_TEXT:
            raise ChannelError(
                f"Nothing was typed: focus is on {focus_before.describe()}, "
                f"which does not take text. Put focus in the field first, "
                f"with activate or Tab, then type.")
        held = _clear_modifiers()
        before = _witness(hwnd)
        what = f"typed {len(text)} characters"
        after = None
        restored = True
        # A LINE BREAK IS PASTED, never typed: injected as a character most
        # controls ignore it, and sent as Enter it submits a single-line form.
        if len(text) > _CLIPBOARD_OVER or "\n" in text or "\r" in text:
            restored = self._paste(text, hwnd, focus_before)
            _drain(hwnd)
        else:
            _type_paced(text)
            _drain(hwnd)
            after = self._settled_focus(focus_before)
            if _field_dropped(focus_before, after, text):
                _log(f"{what}: the field holds {after.length} "
                     f"({after.value!r}), so the keystrokes were dropped; "
                     f"replacing it by paste")
                restored = self._replace_by_paste(text, hwnd)
                _drain(hwnd)
                after = self._settled_focus(focus_before)
                what = (f"pasted {len(text)} characters after the field "
                        f"dropped the typing")
        # JUDGED BY THE FOCUSED FIELD, like a key: WinUI and browsers never
        # move the Win32 witness, which reports text that arrives as nothing
        # observable changing.
        result = _noting_held(
            self._key_verdict(hwnd, before, focus_before, what, after=after,
                              pid=pid),
            held)
        if restored:
            return result
        return result.noted(_CLIPBOARD_KEPT, _CLIPBOARD_KEPT_WARNING)

    def _replace_by_paste(self, text, hwnd):
        """Select the field's contents and paste over them.

        THE PASTE REPLACES RATHER THAN ADDS, because what the dropped typing
        left behind is in the field: pasting at the caret turns "put back"
        into "kput back". Whatever the field ends up holding is reported, so
        a field that mangles the paste too is not claimed as a success.
        Return whether the user's clipboard was put back.
        """
        _clear_modifiers()
        _send(_control_chord("A"))
        _drain(hwnd)
        # READ AGAIN AFTER THE SELECT: Ctrl+A moves the selection and caret,
        # both part of `Focus.state`, so against `focus_before` the paste
        # reads as arrived at the first poll and the user's clipboard goes
        # back before the target has pasted.
        return self._paste(text, hwnd, uia.focus_in())

    def send_key(self, target, key, times=1, stop_on=None):
        hwnd = self._require_focus(target)
        pid = _pid_of(hwnd)
        windows_before = _app_windows(pid)
        return _with_opened(self._send_key(hwnd, key, times, stop_on, pid),
                            hwnd, pid, windows_before)

    def _send_key(self, hwnd, key, times, stop_on, pid):
        held = _clear_modifiers()
        character = self._typed_character(key)
        # Only a real letter or digit key: a reading mode never sees a
        # character sent as itself.
        quick_nav = False
        if character is not None:
            batches = [_unicode_events(character)]
            # A character, like a letter: a reading mode may take it.
            reader_may_take = True
        else:
            mods, vk = parse_key(key)
            batches = _press_batches(mods, vk)
            reader_may_take = _reader_may_take(mods, vk)
            quick_nav = reader_may_take and _is_quick_nav(vk)
        times = max(1, min(int(times or 1), MOST_PRESSES))
        wanted = (stop_on or "").strip().lower()
        before = _witness(hwnd)
        focus_before = uia.focus_in(dialog=True)
        # Taken only where focus can be read: it is the fallback for a key
        # that leaves focus and its control unchanged.
        still = _still_picture(hwnd) if focus_before is not None else None
        if wanted and focus_before is None:
            raise ChannelError(
                "Nothing was sent: focus cannot be read in this window, so "
                "there is no telling when it reaches that control. Give an "
                "exact number of presses instead.")
        if times == 1 and not wanted:
            _send_press(batches)
            _drain(hwnd)
            return _noting_held(
                self._key_verdict(hwnd, before, focus_before,
                                  f"pressed {key}",
                                  reader_may_take=reader_may_take,
                                  quick_nav=quick_nav, still=still, pid=pid),
                held)
        return _noting_held(
            self._press_repeatedly(hwnd, key, batches, times, stop_on,
                                   before, focus_before, reader_may_take,
                                   still, quick_nav=quick_nav, pid=pid),
            held)

    def _press_repeatedly(self, hwnd, key, batches, times, stop_on, before,
                          focus_before, reader_may_take, still=None,
                          quick_nav=False, pid=None):
        """Press, then wait for focus to settle before the next press: a list
        that is still moving takes the next arrow from where it was. Stops
        early on reaching `stop_on`, when focus can no longer be read to look
        for it, or when a press no longer moves focus, which is the end of a
        list.

        STOPS AS SOON AS ANOTHER WINDOW IS IN FRONT, the target's own dialog
        included, where `in_front` would call that the target: a repeated
        Ctrl+W that closes the window, or a Delete that opens a confirmation,
        would send the rest to whatever took its place.

        A quick navigation key is pressed every time: in a document it moves
        the screen reader's cursor and leaves focus where it is, so focus
        standing still is not the end of anything."""
        wanted = (stop_on or "").strip().lower()
        front = win32gui.GetForegroundWindow()
        focus = focus_before
        pressed = 0
        reached = stuck = lost = left = interrupted = False
        while pressed < times:
            _send_press(batches)
            pressed += 1
            _drain(hwnd)
            after = self._settled_focus(focus) if focus is not None else None
            if pressed < times:
                interrupted = self.interrupted()
                left = win32gui.GetForegroundWindow() != front
                if interrupted or left:
                    focus = after
                    break
            if focus is None:
                continue
            if after is None:
                focus = None
                if wanted:
                    lost = True
                    break
                continue
            if wanted and after.is_called(wanted):
                reached = True
                focus = after
                break
            if not _focus_changed(focus, after):
                if quick_nav:
                    continue
                stuck = True
                break
            focus = after
        what = f"pressed {key} {pressed} {'time' if pressed == 1 else 'times'}"
        if interrupted:
            # Not judged by focus, which the pause dialog now has.
            return ActionResult(None, NO_EVIDENCE, what,
                                action=what).noted(INTERRUPTED)
        result = self._key_verdict(hwnd, before, focus_before, what,
                                   after=focus, reader_may_take=reader_may_take,
                                   quick_nav=quick_nav, still=still, pid=pid)
        if left:
            result = result.noted(LEFT_FRONT)
        elif lost:
            result = result.noted(LOST_FOCUS)
        elif wanted and not reached:
            result = result.noted(
                f"Focus never reached anything called '{stop_on}'.")
        if stuck:
            result = result.noted(
                "The last press did not move focus, so it stopped there.")
        return result

    def _settled_focus(self, focus_before, budget=None, ignore=None,
                       grace=None):
        """Where focus is once a key has had time to move it, or None if it
        cannot be read. `budget` defaults to `_FOCUS_SETTLE`. A focus for
        which `ignore` is true does not end the wait, but once one is seen
        at most `grace` more is waited."""
        deadline = time.monotonic() + (
            _FOCUS_SETTLE if budget is None else budget)
        while True:
            after = uia.focus_in()
            now = time.monotonic()
            if after is None or now >= deadline:
                return after
            if _focus_changed(focus_before, after):
                if not (ignore and ignore(after)):
                    return after
                if grace is not None:
                    deadline = min(deadline, now + grace)
            time.sleep(_POLL)

    def _moved(self, hwnd, what, where, dialog_before):
        """The report of focus moving to `where`, naming a dialog that opened
        or closed with it. `dialog_before` is the reading's `dialog`: None
        when it was not read, so nothing is said about dialogs.

        A MODAL'S PAGE IS INERT, so a status line it updates as it closes is
        announced to nobody. The live regions are read when a dialog opens
        and again when it closes, and any that changed are reported.
        """
        if dialog_before is not None:
            now = uia.focused_dialog() or ()
            if now and (not dialog_before or now[0] != dialog_before[0]):
                self._live_before[hwnd] = uia.live_regions(hwnd)
                name = f"dialog '{now[1]}'" if now[1] else "a dialog"
                return f"{what}, and {name} opened, with focus on {where}."
            if dialog_before and not now:
                name = (f"dialog '{dialog_before[1]}'" if dialog_before[1]
                        else "the dialog")
                text = f"{what}, and {name} closed, and focus moved to {where}."
                earlier = self._live_before.pop(hwnd, [])
                changed = [said for said in uia.live_regions(hwnd)
                           if said not in earlier]
                if changed:
                    quoted = "; ".join(f"'{said}'" for said in changed)
                    text += f" The page's status now says {quoted}."
                return text
        return f"{what}, and focus moved to {where}."

    def _key_verdict(self, hwnd, before, focus_before, what, after=None,
                     reader_may_take=False, quick_nav=False, still=None,
                     pid=None):
        """Judge a key press by where focus went, falling back to the witness.
        `after` is where focus already settled, if the caller waited for it.
        `reader_may_take` adds the reading-mode warning to an unchanged result;
        on a chord or a key like F5 it misleads, since those pass through.
        `quick_nav`: a letter or digit key, which in a document is the screen
        reader's quick navigation, reported as READER when focus stays put.
        `still` is a picture from before the key (`_still_picture`), the
        evidence for a key that changes only what is drawn. `pid` is the
        target's process, for `_closed`.

        WHERE FOCUS ENDS UP IS ALWAYS REPORTED, moved or not: "focus is still
        on Apply" tells Claude where the key started from.
        """
        if focus_before is None:
            return self._verdict(hwnd, before, what)
        if after is None:
            after = self._settled_focus(focus_before)
        closed = _closed(hwnd, what, pid)
        if closed is not None:
            return closed
        if after is None:
            return self._verdict(hwnd, before, what)
        moved = _focus_changed(focus_before, after)
        _log(f"{what}: focus {focus_before.describe()} -> {after.describe()}")
        if not after.same_control(focus_before) and _reads_alike(
                focus_before, after):
            return ActionResult(
                None, NO_EVIDENCE,
                f"{what}. Focus is on {after.describe()}, which reads exactly "
                f"as before, so there is no telling whether it moved or "
                f"anything changed.",
                action=f"{what}. Focus is on {after.describe()}")
        if not after.same_control(focus_before):
            entered = (after.container is not None
                       and after.container != focus_before.container)
            where = after.describe(with_container=entered)
            return ActionResult(True, MOVED,
                                self._moved(hwnd, what, where,
                                            focus_before.dialog))
        if moved:
            changes = after.changes_from(focus_before) or ["changed"]
            return ActionResult(
                True, MOVED, f"{what}, and {focus_before.label()} "
                f"{', '.join(changes)}.")
        # Ahead of the redraw: the reader scrolling to where its cursor
        # landed redraws the page, and is not the page doing something.
        if (quick_nav and after.role not in _OWN_KEYS
                and uia.focus_in_document()):
            _log(f"{what}: focus unchanged in a document, quick navigation")
            return ActionResult(
                None, READER,
                f"{what}. Focus stayed on {after.describe()}, as it does for "
                f"a quick navigation key: your screen reader moved its own "
                f"cursor, which cannot be read from here, and says what it "
                f"landed on",
                action=f"{what}. Focus stayed on {after.describe()}")
        # Unchanged is still not proof the key went nowhere: it may have done
        # something that is not focus or a value, such as zooming, selecting
        # or scrolling. A window that was still and has redrawn shows it.
        if still is not None and capture.moved(still,
                                               capture.fingerprint(hwnd)):
            _log(f"{what}: focus unchanged, the window redrew")
            return ActionResult(
                None, REDREW,
                f"{what}. Focus stayed on {after.describe()} and it did not "
                f"change, but the window redrew straight after, so the key "
                f"probably did something there, such as zooming or selecting",
                action=f"{what}. Focus stayed on {after.describe()}")
        detail = (f"{what}, but focus stayed on {after.describe()} and it "
                  f"did not change.")
        if reader_may_take and after.role in _OWN_KEYS:
            detail += (" It may already have been at the end, or this control "
                       "does not use that key.")
        elif reader_may_take:
            detail += (" In a web page, an arrow or a letter that changes "
                       "nothing was probably taken by the screen reader's "
                       "reading mode.")
        return ActionResult(None, NO_EVIDENCE, detail,
                            action=f"{what}. Focus stayed on {after.describe()}")

    def see(self, target, grid=True):
        shot = super().see(target, grid)
        _log(f"see: {shot.width}x{shot.height} via {shot.source}, "
             f"{len(shot.png)} bytes, {shot.marked} outlined, "
             f"{shot.hidden} covered"
             f"{', RENUMBERED since the last look' if shot.renumbered else ''}")
        return shot

    def describe(self, target, containing=None, within=None):
        reading = super().describe(target, containing, within)
        hwnd = self._hwnd(target)
        numbered = self._numbered.get(hwnd, {})
        # The title now, not the one from when the window was listed.
        _log(f"look: {win32gui.GetWindowText(hwnd)!r}, {len(numbered)} numbered"
             f"{f', only those mentioning {containing!r}' if containing else ''}"
             f"{f', only those within the {within}' if within else ''}"
             f"{', nothing readable' if reading.empty else ''}")
        return reading

    def read(self, target, index=None, containing=None):
        text = super().read(target, index, containing)
        what = f"number {index}" if index is not None else "the window"
        if containing:
            what += f" containing {containing!r}"
        _log(f"read: {what}, {text.count(chr(10)) + 1} lines")
        return text

    def click(self, target, x, y, button="left", count=1):
        """Click a point inside the target's client area.

        NEVER RETRIED: a second click buys the thing twice or toggles a setting
        back. So an unverifiable click reports no evidence rather than a
        failure, which would invite a second one.
        """
        if button not in _BUTTONS:
            raise ChannelError(f"There is no {button} mouse button.")
        count = max(1, min(2, int(count)))
        hwnd = self._require_focus(target)
        # A click with Ctrl or Shift held is a different gesture: one adds to
        # a selection, the other extends it.
        held = _clear_modifiers()
        screen_x, screen_y = self._point_on(hwnd, x, y)
        down, up = _button_flags(button)
        moved = _absolute(screen_x, screen_y)
        _send([_mouse_event(_MOVE, moved[0], moved[1])], what="the click")
        before_spot = self._hover_settled(hwnd, x, y)
        # Checked again: something can open over the point while the pointer
        # rests on it, a tooltip or a hover menu.
        self._point_on(hwnd, x, y)
        before_witness = _witness(hwnd)
        before_pixels = capture.fingerprint(hwnd)
        events = [_mouse_event(_MOVE, moved[0], moved[1])]
        for _ in range(count):
            events.append(_mouse_event(down))
            events.append(_mouse_event(up))
        _send(events, what="the click")
        _drain(hwnd)
        what = f"clicked at {x}, {y}" if count == 1 else f"double clicked at {x}, {y}"
        return _noting_held(
            self._pointer_evidence(hwnd, before_pixels, before_witness, what,
                                   spot=(x, y, before_spot)),
            held)

    def drag(self, target, from_x, from_y, to_x, to_y, button="left"):
        """Press at one point, travel to another, release.

        THE RELEASE IS IN A `finally`, WHICH IS WHY THIS IS ONE CALL RATHER
        THAN THREE. A gesture abandoned half way leaves the button down for
        Windows: every later click selects, windows follow the pointer, files
        move, and a blind user cannot see it has happened.

        NOT INTERRUPTIBLE ONCE THE BUTTON IS DOWN. Pause and stop are answered
        before the press and after the release.

        Both ends are checked before anything is sent, and both are in the
        target. Whether an injected drag could carry a file in from the shell
        is unmeasured, neither proven to work nor proven impossible.
        """
        if button not in _BUTTONS:
            raise ChannelError(f"There is no {button} mouse button.")
        hwnd = self._require_focus(target)
        held = _clear_modifiers()
        start = self._point_on(hwnd, from_x, from_y)
        end = self._point_on(hwnd, to_x, to_y)
        # Below the system drag threshold this would arrive as a click on the
        # origin, which the user was never asked about.
        threshold = max(win32api.GetSystemMetrics(win32con.SM_CXDRAG),
                        win32api.GetSystemMetrics(win32con.SM_CYDRAG))
        if math.hypot(to_x - from_x, to_y - from_y) <= threshold:
            raise ChannelError(
                f"{from_x}, {from_y} and {to_x}, {to_y} are too close together "
                f"to be a drag: Windows would treat it as a click. Nothing was "
                f"sent."
            )
        down, up = _button_flags(button)
        before_witness = _witness(hwnd)
        before_pixels = capture.fingerprint(hwnd)
        _log(f"drag: {from_x},{from_y} to {to_x},{to_y} on "
             f"{hwnd} {win32gui.GetWindowText(hwnd)!r}")
        _send([_mouse_event(_MOVE, *_absolute(*start))], what="the drag")
        time.sleep(_DRAG_HOLD)
        _send([_mouse_event(down)], what="the drag")
        try:
            time.sleep(_DRAG_HOLD)
            for point in _drag_path(start, end):
                _send([_mouse_event(_MOVE, *_absolute(*point))], what="the drag")
                time.sleep(_DRAG_STEP_PAUSE)
            time.sleep(_DRAG_HOLD)
        finally:
            _send([_mouse_event(up)], what="the drag")
        _drain(hwnd)
        return _noting_held(
            self._pointer_evidence(
                hwnd, before_pixels, before_witness,
                f"dragged from {from_x}, {from_y} to {to_x}, {to_y}",
            ),
            held)

    def scroll(self, target, x, y, amount):
        """Scroll the view under a point.

        THE POINTER IS MOVED FIRST: a wheel event goes to whatever is under
        the pointer, not to whatever has focus. Its hover state is left to
        settle before the "before" readings, as for a click.
        """
        hwnd = self._require_focus(target)
        held = _clear_modifiers()
        screen_x, screen_y = self._point_on(hwnd, x, y)
        moved = _absolute(screen_x, screen_y)
        _send([_mouse_event(_MOVE, moved[0], moved[1])], what="the scroll")
        before_spot = self._hover_settled(hwnd, x, y)
        before_witness = _witness(hwnd)
        before_pixels = capture.fingerprint(hwnd)
        # Negated: a positive wheel delta scrolls up, and a positive amount
        # here means down.
        _send([
            _mouse_event(_MOVE, moved[0], moved[1]),
            _mouse_event(MOUSEEVENTF_WHEEL,
                         data=ctypes.c_uint32(-int(amount) * _WHEEL_DELTA).value),
        ], what="the scroll")
        _drain(hwnd)
        direction = "down" if amount > 0 else "up"
        what = f"scrolled {direction} by {abs(int(amount))}"
        # A scroll MAY claim success from a repaint, unlike a click: repainting
        # is what scrolling does, and a scroll arriving twice costs nothing.
        changed = capture.moved(before_pixels, capture.fingerprint(hwnd))
        if not changed and capture.moved(
                before_spot, capture.spot(hwnd, x, y)):
            changed = True
        if changed is None:
            result = self._verdict(hwnd, before_witness, what)
        elif changed:
            result = ActionResult(True, MOVED, f"{what}, and the view moved")
        else:
            result = ActionResult(
                False, NO_CHANGE,
                f"{what}, and nothing moved. It may already be at the end, or "
                f"the thing under that point may not scroll"
            )
        return _noting_held(result, held)

    # ---- internals -------------------------------------------------------

    def _point_on(self, hwnd, x, y):
        """Turn a client point into a screen point, refusing anything else.

        The bounds check catches a coordinate read off a picture of a window
        since resized. The hit test catches the point being covered by another
        window. It compares the ROOT of whatever is under the point, since a
        click lands on a child control rather than on the window itself.
        """
        width, height = win32gui.GetClientRect(hwnd)[2:]
        if not (0 <= x < width and 0 <= y < height):
            raise ChannelError(
                f"{x}, {y} is outside the window, which is {width} by {height}. "
                f"Look again: it may have been resized since you last saw it."
            )
        screen_x, screen_y = win32gui.ClientToScreen(hwnd, (x, y))
        under = win32gui.WindowFromPoint((screen_x, screen_y))
        root = _user32.GetAncestor(under, _GA_ROOT) if under else 0
        if root != hwnd and not _is_popup_of(root, hwnd):
            title = win32gui.GetWindowText(root) if root else ""
            _log(f"REFUSED click at {x},{y}: {title!r} is on top there "
                 f"({_window_facts(root)})")
            raise ChannelError(
                f"{_covering(root, title)} is covering that point, so the "
                f"click would have landed there. Nothing was sent."
            )
        return screen_x, screen_y

    def _pointer_evidence(self, hwnd, before_pixels, before_witness, what,
                          spot=None):
        """What a pointer gesture knows about itself, which is less than it looks.

        NOTHING CHEAP AND LOCAL CAN TELL A CLICK HIT WHAT IT AIMED AT, so this
        never answers True. Every signal fires for a miss as readily as a hit:
        the button under the old pointer position drops its hover highlight (a
        click on empty space reads as a repaint), a focused field blinks its
        caret, and focus and title move for the wrong control too. A change at
        the clicked `spot` (x, y, reading before) is the strongest of them,
        since the hover is already drawn by then, but it still shows only that
        something there redrew, not that it was the control meant. The detail
        says which kind of cannot-tell it is; looking afterwards is the only
        confirmation. A drag has strictly less to go on.
        """
        changed, here = self._settled_change(hwnd, before_pixels, spot)
        if here:
            return ActionResult(
                None, NO_EVIDENCE,
                f"{what}, and the spot clicked redrew straight after. That "
                f"shows something there changed, not that it was the control "
                f"you meant"
            )
        if changed is None:
            # NOT `_verdict`, WHICH CAN ANSWER True from a title or focus
            # change, and those move for a miss too. The witness is logged
            # only.
            _log(f"{what}: pixels unreadable, witness "
                 f"{'changed' if _witness(hwnd) != before_witness else 'unchanged'}")
            return ActionResult(
                None, NO_EVIDENCE,
                f"{what}, and the window could not be photographed, so there "
                f"is no way to tell whether anything changed. Look before "
                f"deciding what happened"
            )
        if changed and spot:
            return ActionResult(
                None, NO_EVIDENCE,
                f"{what}, and the screen changed afterwards, but not at the "
                f"spot clicked. Something may have opened elsewhere, or the "
                f"window may have redrawn for its own reasons"
            )
        if changed:
            return ActionResult(
                None, NO_EVIDENCE,
                f"{what}, and the screen did change afterwards, though that "
                f"only shows something repainted"
            )
        # "In the N seconds after", never "at all": a slow app can draw later.
        return ActionResult(
            None, NO_EVIDENCE,
            f"{what}, and nothing on screen changed in the "
            f"{_SETTLE_FOR:.0f} seconds after it. A slow application may still "
            f"be drawing, so look before deciding it did nothing"
        )

    @staticmethod
    def _settled_change(hwnd, before_pixels, spot=None):
        """Did the window change, and did the spot, allowing a slow app time
        to catch up? Answers (window, spot), each True, False or None.

        `_drain` watches the Win32 witness, which a self-drawing app never
        changes, so it returns while the app is still working: the RODECaster
        app draws a page about seven seconds after the click returns. The
        wait ends the moment either changes, which relies on `capture.moved`
        tolerating idle noise such as a blinking caret.
        """
        deadline = time.monotonic() + _SETTLE_FOR
        while True:
            changed = capture.moved(before_pixels, capture.fingerprint(hwnd))
            here = None
            if spot is not None:
                x, y, before_spot = spot
                here = capture.moved(before_spot, capture.spot(hwnd, x, y))
            if (changed or here or changed is None
                    or time.monotonic() >= deadline):
                return changed, here
            time.sleep(_SETTLE_POLL)

    @staticmethod
    def _hover_settled(hwnd, x, y):
        """The spot under the pointer once it has stopped changing, or the
        last reading when it never does within `_HOVER_FOR`."""
        deadline = time.monotonic() + _HOVER_FOR
        time.sleep(_HOVER_FIRST)
        last = capture.spot(hwnd, x, y)
        while last is not None and time.monotonic() < deadline:
            time.sleep(_HOVER_POLL)
            now = capture.spot(hwnd, x, y)
            if capture.moved(last, now) is False:
                return now
            last = now
        return last

    def _require_focus(self, target):
        """Refuse to send input to a window that is not in front: injected
        input goes to whatever holds the foreground. One of its own dialogs in
        front counts as the target (see `in_front`)."""
        hwnd = self._hwnd(target)
        if not in_front(hwnd):
            front = win32gui.GetForegroundWindow()
            _log(f"REFUSED: target {hwnd} {target.name!r} is not in front; "
                 f"front is {front} {win32gui.GetWindowText(front)!r}")
            raise ChannelError(
                f"{self.title_of(target)} is not in front any more, so nothing "
                "was sent. "
                "Bring it forward first."
            )
        return hwnd

    def _verdict(self, hwnd, before, what, focused=None):
        """Did it land? Answer honestly, including "cannot tell". `focused`
        describes the pressed control, when focus arrived on it."""
        after = _witness(hwnd)
        note = f" Focus is now on {focused} itself." if focused else ""
        action = f"{what}.{note}" if note else what
        _log(f"{what}: witness {'changed' if before != after else 'unchanged'}")
        if before is None or after is None:
            return ActionResult(None, NO_EVIDENCE,
                                f"{what}, and there was no way to check it."
                                f"{note}",
                                action=action)
        if before != after:
            return ActionResult(True, MOVED,
                                f"{what}, and the window changed.{note}")
        # Unchanged is NOT proof of nothing happening: the witness is blind to
        # any app that draws its own caret and keeps focus on one child.
        # `what` can hold a "but" of its own, so this is a new sentence then.
        nothing = (". Nothing" if ", but " in what else ", but nothing")
        apart = (f" apart from focus, which is now on {focused} itself"
                 if focused else "")
        return ActionResult(None, NO_EVIDENCE,
                            f"{what}{nothing} observable changed{apart}.",
                            action=action)

    def _paste(self, text, hwnd, focus_before):
        """Put text in through the clipboard, and put the user's clipboard
        back, whatever happens in between (see `clipboard`). Return whether
        it was put back."""
        with clipboard.Borrowed(text) as borrowed:
            self._send_paste(hwnd, focus_before)
        return borrowed.restored

    @staticmethod
    def _send_paste(hwnd, focus_before):
        """Send Ctrl+V and wait for it to arrive, sending it again only when
        the field proves the first one missed."""
        _send(_control_chord("V"))
        # WAIT FOR THE PASTE BEFORE RESTORING, or the target pastes the
        # user's own clipboard. The only evidence it has read it is
        # something changing.
        if _wait_for_paste(hwnd, focus_before):
            return
        # PASTED AGAIN ONLY WHEN THE FIELD PROVES THE FIRST ONE MISSED:
        # anywhere else a paste nobody could see may still have arrived,
        # and a second would double it.
        if _paste_missed(focus_before, uia.focus_in()):
            _log("paste: the field still reads as before, so pasting "
                 "again")
            _send(_control_chord("V"))
            if _wait_for_paste(hwnd, focus_before):
                return
        _log("paste: nothing changed, so the paste may not have "
             "arrived; the clipboard is being restored anyway")

    @staticmethod
    def _typed_character(key):
        """The character to send as itself, or None for an ordinary key.

        A CHARACTER THAT NEEDS AltGr IS SENT AS THE CHARACTER, as type_text
        sends it. Injected as Ctrl+Alt plus its key, the euro sign types
        nothing in Notepad. So is one the layout has no key for at all.
        """
        text = str(key).strip()
        if len(text) != 1 or not text.isprintable() or text.isspace():
            return None
        scan = win32api.VkKeyScan(text)
        return text if scan == -1 or scan & _NEEDS_ALTGR else None



def _is_front(hwnd):
    return win32gui.GetForegroundWindow() == hwnd


def bring_forward(hwnd, holds_front=_is_front):
    """Put a window in front, against Windows' foreground lock, and say
    whether it arrived. Any window, our own included: see `_force_foreground`.
    Blocks for up to a few seconds, so never on a UI thread.

    `holds_front(hwnd)` says whether the front counts as the window. A drive
    target passes `in_front`, so an app that hands activation to its own open
    dialog has arrived rather than slipped back."""
    # Tried more than once: the first attempt often loses a race with a
    # window that is still opening.
    for attempt in range(3):
        _force_foreground(hwnd)
        if _arrives(hwnd, holds_front):
            lost_to = _slips_back(hwnd, holds_front)
            if lost_to is None:
                _log(f"focus: arrived on attempt {attempt + 1}")
                return True
            _log(f"focus: attempt {attempt + 1} arrived, then lost the front "
                 f"to {lost_to} {win32gui.GetWindowText(lost_to)!r}")
            continue
        now = win32gui.GetForegroundWindow()
        _log(f"focus: attempt {attempt + 1} failed, front is now "
             f"{now} {win32gui.GetWindowText(now)!r}")
    return False


def _arrives(hwnd, holds_front):
    deadline = time.monotonic() + _FOREGROUND_TIMEOUT
    while time.monotonic() < deadline:
        if holds_front(hwnd):
            return True
        time.sleep(_POLL)
    return False


def _slips_back(hwnd, holds_front):
    """The window that takes the front from `hwnd` within
    `_FOREGROUND_SETTLE`, or None if it keeps it.

    A FORCED ARRIVAL CAN BE UNDONE AT ONCE. A window handed back from
    Notepad to Claudio can reach the front and lose it again within this
    time, to the shell or to Notepad."""
    deadline = time.monotonic() + _FOREGROUND_SETTLE
    while time.monotonic() < deadline:
        time.sleep(_POLL)
        if not holds_front(hwnd):
            return win32gui.GetForegroundWindow()
    return None


def masked_alt_tap():
    """An injected Alt tap, which makes this process the one with the latest
    input, so Windows lets it take the foreground. False if Windows refused
    the input.

    MASKED: the tap reaches the app in front, and a lone Alt moves its focus
    to the menu bar (Notepad is left on its File menu, or its tab). Alt with
    another key in between is a chord, which arms no menu, and 0xE8 is
    unassigned, so the chord does nothing either. AutoHotkey's menu mask key,
    for the same reason."""
    try:
        _send([
            _key_event(win32con.VK_MENU),
            _key_event(_VK_MENU_MASK),
            _key_event(_VK_MENU_MASK, flags=KEYEVENTF_KEYUP),
            _key_event(win32con.VK_MENU, flags=KEYEVENTF_KEYUP),
        ])
    except ChannelError:
        return False
    return True


def _force_foreground(hwnd):
    """Get a window to the front, against Windows' foreground lock.

    SetForegroundWindow FAILS SILENTLY from a process without recent user
    input, and answering a global hotkey does not count: the window just
    flashes in the taskbar. Three things together, each covering a case the
    others miss:

      - A synthetic ALT tap, which satisfies the recent-input test, when
        another process holds the foreground.
      - AttachThreadInput to the thread that owns the foreground now.
      - BringWindowToTop and SetActiveWindow, for a window allowed up but
        not activated.

    None is a guarantee, so the caller polls the foreground afterwards.
    """
    if win32gui.IsIconic(hwnd):
        win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
    # ASFW_ANY, in case the target itself is what raises the window.
    if not _user32.AllowSetForegroundWindow(-1):
        _log(f"foreground: AllowSetForegroundWindow refused "
             f"({ctypes.get_last_error()})")
    current = win32gui.GetForegroundWindow()
    theirs, owner = (win32process.GetWindowThreadProcessId(current)
                     if current else (0, 0))
    # NO ALT TAP WHEN THE FOREGROUND IS ALREADY OURS: the lock does not
    # apply, and injected input is delivered asynchronously, so the tap can
    # reach the window being raised. A browser takes a lone Alt as "focus
    # the menu button", leaving keyboard focus out of the page.
    if owner != os.getpid():
        # Refused when the window in front runs with higher privileges. The
        # tap is one of three tries, and the caller's poll decides.
        masked_alt_tap()
    ours = win32api.GetCurrentThreadId()
    attached = bool(theirs) and theirs != ours
    if attached:
        attached = bool(_user32.AttachThreadInput(ours, theirs, True))
    _log(f"  attach ours={ours} theirs={theirs} ok={attached}")
    try:
        for attempt in (win32gui.SetForegroundWindow,
                        win32gui.BringWindowToTop,
                        win32gui.SetActiveWindow):
            try:
                attempt(hwnd)
                _log(f"  {attempt.__name__}: no error")
            except Exception as exc:
                # None reports usefully; the poll in `bring_forward` decides.
                _log(f"  {attempt.__name__}: {exc}")
                continue
    finally:
        if attached:
            _user32.AttachThreadInput(ours, theirs, False)
