"""Keys as Claude names them, read and pressed on a Mac: the counterpart of
`win/selfdrive/native.py`'s `parse_key` and its key events.

  - KEYS ARE READ INTO WINDOWS' VIRTUAL-KEY CODES (`selfdrive.keys`), which
    the shared drive logic judges, and pressed as the Mac key at the same
    place. "cmd" and "command" are Windows' Windows key, VK_LWIN, so "win+s"
    and "cmd+s" are the same chord; "alt" and "option" are one key too.
  - A CHARACTER IS FOUND ON THE USER'S OWN LAYOUT (`_layout`), so Command+Z
    on a French keyboard is the key that types z there, which is what an
    app's key equivalent matches. Its virtual-key code is the code of the
    key in that place on a US keyboard.
  - THE LAYOUT IS READ ON THE MAIN THREAD: Text Input Sources stop the
    process when asked from any other thread on macOS 14 and later.
  - EVERY POSTED EVENT CARRIES `STAMP` in kCGEventSourceUserData, which is
    how `presence` tells the drive's input from the user's
    (DevTools/selfdrive_mac_input.py --stamp).
"""

import ctypes
import ctypes.util
import threading
import time

import Quartz

from mac.key_codes import CHARACTER_KEYS, MAC_CODES
from selfdrive import keys
from selfdrive.channel import ChannelError


# 'Clau', read back by `presence` from every event this module posts.
STAMP = 0x436C6175

VK_BACK = 0x08
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_ESCAPE = 0x1B
VK_SPACE = 0x20
VK_LEFT, VK_UP, VK_RIGHT, VK_DOWN = 0x25, 0x26, 0x27, 0x28
VK_INSERT = 0x2D
VK_DELETE = 0x2E
VK_LWIN = 0x5B
VK_APPS = 0x5D
_VK_F1 = 0x70
VK_OEM_PLUS = 0xBB

MODIFIERS = {
    "ctrl": VK_CONTROL, "control": VK_CONTROL,
    "alt": VK_MENU, "option": VK_MENU, "opt": VK_MENU,
    "shift": keys.SHIFT,
    "cmd": VK_LWIN, "command": VK_LWIN, "win": VK_LWIN, "windows": VK_LWIN,
    "meta": VK_LWIN, "super": VK_LWIN,
}

NAMED_KEYS = {
    "enter": keys.RETURN, "return": keys.RETURN, "tab": keys.TAB,
    "escape": VK_ESCAPE, "esc": VK_ESCAPE, "space": VK_SPACE,
    "backspace": VK_BACK, "delete": VK_DELETE, "del": VK_DELETE,
    "forwarddelete": VK_DELETE, "insert": VK_INSERT, "help": VK_INSERT,
    "home": keys.HOME, "end": keys.END,
    "pageup": keys.PAGE_UP, "pagedown": keys.PAGE_DOWN,
    "pgup": keys.PAGE_UP, "pgdn": keys.PAGE_DOWN,
    "prior": keys.PAGE_UP, "next": keys.PAGE_DOWN,
    "up": VK_UP, "down": VK_DOWN, "left": VK_LEFT, "right": VK_RIGHT,
}
NAMED_KEYS.update({f"f{n}": _VK_F1 + n - 1 for n in range(1, 13)})

_POSITION_VK = {code: vk for vk, code in CHARACTER_KEYS.items()}
_MODIFIER_FLAGS = {
    VK_LWIN: Quartz.kCGEventFlagMaskCommand,
    keys.SHIFT: Quartz.kCGEventFlagMaskShift,
    VK_MENU: Quartz.kCGEventFlagMaskAlternate,
    VK_CONTROL: Quartz.kCGEventFlagMaskControl,
}
# What a Mac keyboard itself sets on these keys' events, and some apps read:
# an arrow is a keypad key and a function key, and the keys above the arrows
# are function keys.
_ARROW_FLAGS = (Quartz.kCGEventFlagMaskNumericPad
                | Quartz.kCGEventFlagMaskSecondaryFn)
_KEY_FLAGS = {
    **{vk: _ARROW_FLAGS for vk in (VK_LEFT, VK_UP, VK_RIGHT, VK_DOWN)},
    **{vk: Quartz.kCGEventFlagMaskSecondaryFn for vk in (
        keys.HOME, keys.END, keys.PAGE_UP, keys.PAGE_DOWN, VK_DELETE,
        VK_INSERT, *range(_VK_F1, _VK_F1 + 12))},
}


# ---- the user's layout --------------------------------------------------

_SHIFT_STATE = 0x02         # shiftKey >> 8, as UCKeyTranslate takes it
_ACTION_DISPLAY = 3         # kUCKeyActionDisplay
_NO_DEAD_KEYS = 1           # kUCKeyTranslateNoDeadKeysMask
_LAYOUT_CHANGED = "com.apple.Carbon.TISNotifySelectedKeyboardInputSourceChanged"

_lock = threading.Lock()
_characters = None          # {character: (Mac key code, needs Shift)}
_watching = False


def _carbon():
    carbon = ctypes.CDLL(ctypes.util.find_library("Carbon"))
    cf = ctypes.CDLL(ctypes.util.find_library("CoreFoundation"))
    carbon.TISCopyCurrentKeyboardLayoutInputSource.restype = ctypes.c_void_p
    carbon.TISGetInputSourceProperty.argtypes = [ctypes.c_void_p,
                                                 ctypes.c_void_p]
    carbon.TISGetInputSourceProperty.restype = ctypes.c_void_p
    carbon.LMGetKbdType.restype = ctypes.c_uint8
    carbon.UCKeyTranslate.argtypes = [
        ctypes.c_void_p, ctypes.c_uint16, ctypes.c_uint16, ctypes.c_uint32,
        ctypes.c_uint32, ctypes.c_uint32, ctypes.POINTER(ctypes.c_uint32),
        ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong),
        ctypes.POINTER(ctypes.c_uint16)]
    carbon.UCKeyTranslate.restype = ctypes.c_int32
    cf.CFDataGetBytePtr.argtypes = [ctypes.c_void_p]
    cf.CFDataGetBytePtr.restype = ctypes.c_void_p
    cf.CFRelease.argtypes = [ctypes.c_void_p]
    return carbon, cf


def _read_layout():
    """{character: (key code, needs Shift)} for the layout in use, the
    unshifted reading of a key winning. Empty when the layout has no
    Unicode table, as an input method such as Japanese can have."""
    carbon, cf = _carbon()
    source = carbon.TISCopyCurrentKeyboardLayoutInputSource()
    if not source:
        return {}
    try:
        name = ctypes.c_void_p.in_dll(carbon,
                                      "kTISPropertyUnicodeKeyLayoutData")
        data = carbon.TISGetInputSourceProperty(source, name)
        if not data:
            return {}
        layout = cf.CFDataGetBytePtr(data)
        kind = carbon.LMGetKbdType()
        found = {}
        for shift in (0, _SHIFT_STATE):
            for code in range(128):
                dead = ctypes.c_uint32(0)
                length = ctypes.c_ulong(0)
                chars = (ctypes.c_uint16 * 4)()
                status = carbon.UCKeyTranslate(
                    layout, code, _ACTION_DISPLAY, shift, kind,
                    _NO_DEAD_KEYS, ctypes.byref(dead), 4,
                    ctypes.byref(length), chars)
                if status != 0 or length.value != 1:
                    continue
                character = chr(chars[0])
                if character.isprintable() and character not in found:
                    found[character] = (code, bool(shift))
        return found
    finally:
        cf.CFRelease(source)


def _forget_layout(_note=None):
    global _characters
    with _lock:
        _characters = None


def _watch_layout():
    """Forget the layout whenever the user switches input source."""
    from Foundation import NSDistributedNotificationCenter

    NSDistributedNotificationCenter.defaultCenter()\
        .addObserverForName_object_queue_usingBlock_(
            _LAYOUT_CHANGED, None, None, _forget_layout)


def _layout():
    global _characters, _watching
    with _lock:
        if _characters is not None:
            return _characters
    from mac import main_thread

    def read():
        global _watching
        if not _watching:
            _watch_layout()
            _watching = True
        return _read_layout()

    found = main_thread.on_main(read)
    with _lock:
        _characters = found
    return found


def character_key(character):
    """(Mac key code, needs Shift) typing `character` on the user's layout,
    or None when no key on it types that alone."""
    found = _layout().get(character)
    if found is None and character.isalpha():
        found = _layout().get(character.lower())
        if found is not None:
            found = (found[0], True)
    return found


# ---- reading a key ------------------------------------------------------

def parse_key(key):
    """'cmd+shift+s' into (modifier key codes, key code), as Windows codes:
    see `selfdrive.system`, read by `keys.read`. Raises ChannelError for a
    key it cannot read."""
    mods, name = keys.read(key, MODIFIERS)
    if name == "+" and mods:
        # COMMAND+PLUS IS THE =/+ KEY, the chord apps bind for zooming in.
        # Read as the character it would gain Shift, which no app binds.
        return mods, VK_OEM_PLUS
    if name in NAMED_KEYS:
        return mods, NAMED_KEYS[name]
    if name in MODIFIERS:
        # A modifier as the key itself: Control alone stops VoiceOver.
        return mods, MODIFIERS[name]
    if name in ("apps", "menu"):
        raise ChannelError(
            "A Mac keyboard has no menu key. Open a context menu with "
            "VoiceOver's own keys, or click the control with control held.")
    if len(name) == 1:
        found = character_key(name)
        if found is None:
            raise ChannelError(
                f"{name} is not on this keyboard layout, or needs Option, so "
                f"it cannot be part of a chord. Send it on its own.")
        code, shift = found
        vk = _POSITION_VK.get(code)
        if vk is None:
            raise ChannelError(f"{name} is on a key this channel cannot "
                               f"press. Send it on its own.")
        if shift and keys.SHIFT not in mods:
            mods = mods + [keys.SHIFT]
        return mods, vk
    raise ChannelError(
        f"{key} is not a key this channel knows. Name a key by its "
        f"character, such as cmd+, or cmd+/, or by a name such as "
        f"return, escape, space, pagedown, delete, up or f5.")


def typed_character(key):
    """The character to type as itself rather than press as a key, or None
    for an ordinary key: one needing Option, or one the layout lacks."""
    text = str(key).strip()
    if len(text) != 1 or not text.isprintable() or text.isspace():
        return None
    return text if character_key(text) is None else None


# ---- posting ------------------------------------------------------------

_source = None


def _event_source():
    """A private event source: what the user is holding does not leak into
    the drive's events, and each carries `STAMP`."""
    global _source
    if _source is None:
        _source = Quartz.CGEventSourceCreate(Quartz.kCGEventSourceStatePrivate)
        Quartz.CGEventSourceSetUserData(_source, STAMP)
    return _source


def _post(event):
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)


def press(mods, vk):
    """Press and release one key with `mods` held, all as Windows codes, as
    a keyboard does: each modifier down, the key, each modifier up.

    THE MODIFIERS ARE PRESSED AS KEYS, not only set as flags on the key.
    VoiceOver takes arrow keys and posts them again with the modifiers it
    has seen go down, so Command+Right sent as a flag arrives as Right. And
    a posted flag stays in the session's modifier state until an event
    without it follows, so the ups are in a `finally`: a modifier left down
    turns the user's next key into a shortcut
    (DevTools/selfdrive_mac_input.py)."""
    code = MAC_CODES.get(vk)
    if code is None:
        raise ChannelError(f"There is no Mac key for key code {vk:#x}.")
    if vk in _MODIFIER_FLAGS and vk not in mods:
        mods = list(mods) + [vk]
        code = None
    source = _event_source()
    flags = 0
    down = []
    try:
        for mod in mods:
            flags |= _MODIFIER_FLAGS[mod]
            _key(source, MAC_CODES[mod], True, flags)
            down.append(mod)
        if code is not None:
            _remember(code)
            _key(source, code, True, flags | _KEY_FLAGS.get(vk, 0))
            _key(source, code, False, flags | _KEY_FLAGS.get(vk, 0))
    finally:
        for mod in reversed(down):
            flags &= ~_MODIFIER_FLAGS[mod]
            _key(source, MAC_CODES[mod], False, flags)


def _key(source, code, down, flags):
    event = Quartz.CGEventCreateKeyboardEvent(source, code, down)
    Quartz.CGEventSetFlags(event, flags)
    _post(event)


# ---- VoiceOver's copies of the drive's keys -----------------------------

# How long after the drive posts a key VoiceOver's copy of it is taken as
# that key. Picked: the copy arrives within milliseconds, and a user key of
# the same code inside this window is taken as the drive's.
_ECHO_WITHIN = 0.5
_posted = []        # (Mac key code, when), oldest first
_posted_lock = threading.Lock()


def _remember(code):
    now = time.monotonic()
    with _posted_lock:
        _posted[:] = [(c, t) for c, t in _posted if now - t < _ECHO_WITHIN]
        _posted.append((code, now))


def claim_echo(code):
    """Whether a key-down of `code` without the stamp is a copy of one the
    drive has just posted, using that posting up so it is matched once.

    VOICEOVER POSTS ARROW KEYS AGAIN, as new events without the stamp, so
    `presence` would take the drive's own arrows for the user's."""
    now = time.monotonic()
    with _posted_lock:
        for position, (posted, when) in enumerate(_posted):
            if posted == code and now - when < _ECHO_WITHIN:
                del _posted[position]
                return True
    return False


def type_character(character):
    """Type one character as itself, whatever key would type it."""
    source = _event_source()
    for down in (True, False):
        event = Quartz.CGEventCreateKeyboardEvent(source, 0, down)
        Quartz.CGEventSetFlags(event, 0)
        Quartz.CGEventKeyboardSetUnicodeString(event, len(character.encode(
            "utf-16-le")) // 2, character)
        _post(event)


def modifiers_held():
    """The names of the modifiers physically down now."""
    flags = Quartz.CGEventSourceFlagsState(
        Quartz.kCGEventSourceStateHIDSystemState)
    names = {"command": Quartz.kCGEventFlagMaskCommand,
             "shift": Quartz.kCGEventFlagMaskShift,
             "option": Quartz.kCGEventFlagMaskAlternate,
             "control": Quartz.kCGEventFlagMaskControl}
    return [name for name, mask in names.items() if flags & mask]


# How long the user's own modifiers are given to come up before a step
# injects. Picked, as on Windows.
_MODIFIERS_UP_WITHIN = 0.5


def wait_for_modifiers_up():
    """Wait briefly for the user's modifiers to be released, returning the
    names of any still held. The drive's own events carry their own flags,
    but an app that asks the system which modifiers are down sees the
    user's."""
    deadline = time.monotonic() + _MODIFIERS_UP_WITHIN
    held = modifiers_held()
    while held and time.monotonic() < deadline:
        time.sleep(0.02)
        held = modifiers_held()
    return held


# ---- the mouse ----------------------------------------------------------

_BUTTONS = {
    "left": (Quartz.kCGMouseButtonLeft, Quartz.kCGEventLeftMouseDown,
             Quartz.kCGEventLeftMouseUp, Quartz.kCGEventLeftMouseDragged),
    "right": (Quartz.kCGMouseButtonRight, Quartz.kCGEventRightMouseDown,
              Quartz.kCGEventRightMouseUp, Quartz.kCGEventRightMouseDragged),
    "middle": (Quartz.kCGMouseButtonCenter, Quartz.kCGEventOtherMouseDown,
               Quartz.kCGEventOtherMouseUp, Quartz.kCGEventOtherMouseDragged),
}
BUTTONS = tuple(_BUTTONS)


def _mouse(kind, point, button="left", clicks=None):
    event = Quartz.CGEventCreateMouseEvent(_event_source(), kind, point,
                                           _BUTTONS[button][0])
    Quartz.CGEventSetFlags(event, 0)
    if clicks is not None:
        Quartz.CGEventSetIntegerValueField(
            event, Quartz.kCGMouseEventClickState, clicks)
    _post(event)


def move_to(point):
    _mouse(Quartz.kCGEventMouseMoved, point)


def button(point, button, down, clicks=1):
    _, press_kind, release_kind, _ = _BUTTONS[button]
    _mouse(press_kind if down else release_kind, point, button, clicks)


def drag_to(point, button):
    _mouse(_BUTTONS[button][3], point, button)


def wheel(lines):
    """Scroll by whole lines, positive down. A Mac wheel line is positive
    up, whatever the user's natural scrolling setting, which macOS applies
    to the hardware only."""
    event = Quartz.CGEventCreateScrollWheelEvent2(
        _event_source(), Quartz.kCGScrollEventUnitLine, 1, -int(lines), 0, 0)
    Quartz.CGEventSetFlags(event, 0)
    _post(event)
