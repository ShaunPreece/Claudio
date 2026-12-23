"""The voice key and the listen lock key: what starts and ends a recording, what
holds the microphone open, and how each is spoken.

Apart from the trigger so that settings and spoken text can name the key
without loading the system's watcher (`voice.trigger`). A double tap is never
swallowed. A combination is a system hot key, which the system refuses when
another program already holds it, so a clash is reported rather than silently
sharing the key.

A combination is chosen with a checkbox per modifier and a list of keys, not a
"press the keys you want" field: such a field swallows the keys a screen reader
needs, and what was pressed cannot be heard back.
"""

import sys
from dataclasses import dataclass

import settings
from settings import Setting


_MAC = sys.platform == "darwin"


DOUBLE_CONTROL = "double_control"
DOUBLE_SHIFT = "double_shift"
# A double tap with the other modifier held down throughout. The lock key's
# double taps are these, so that they can never also be the voice key's.
SHIFT_DOUBLE_CONTROL = "shift_double_control"
CONTROL_DOUBLE_SHIFT = "control_double_shift"
COMBINATION = "combination"

# A Mac offers combinations only: a combination needs no permission, and a
# double tap of Control is macOS's own Dictation shortcut
# (`mac.voice_trigger`).
KINDS = ((COMBINATION,) if _MAC
         else (DOUBLE_CONTROL, DOUBLE_SHIFT, COMBINATION))
LOCK_KINDS = ((COMBINATION,) if _MAC
              else (SHIFT_DOUBLE_CONTROL, CONTROL_DOUBLE_SHIFT, COMBINATION))
KIND_LABELS = {
    DOUBLE_CONTROL: "Double tap Control",
    DOUBLE_SHIFT: "Double tap Shift",
    SHIFT_DOUBLE_CONTROL: "Hold Shift and double tap Control",
    CONTROL_DOUBLE_SHIFT: "Hold Control and double tap Shift",
    COMBINATION: "A key combination",
}

# Ordered: the order a combination is written in. (setting name, spoken name,
# RegisterHotKey flag). The flags are Windows', and the Mac's watcher
# translates them: a saved key means the same keys on both systems, with "alt"
# the Mac's Option and "win" its Command.
MODIFIERS = (
    ("ctrl", "Control", 0x0002),
    ("alt", "Option" if _MAC else "Alt", 0x0001),
    ("win", "Command" if _MAC else "Windows", 0x0008),
    ("shift", "Shift", 0x0004),
)
_MOD_FLAG = {name: flag for name, _label, flag in MODIFIERS}
_MOD_LABEL = {name: label for name, label, _flag in MODIFIERS}
# Enough on its own to make a combination safe to take from every program.
# Shift is not: Shift with a letter is a capital letter. Nor is Option on a
# Mac, where Option with a key types a character.
_STRONG_MODS = ("ctrl", "win") if _MAC else ("ctrl", "alt", "win")
MOD_NOREPEAT = 0x4000


def _key_table():
    keys = [(chr(c), c) for c in range(ord("A"), ord("Z") + 1)]
    keys += [(chr(c), c) for c in range(ord("0"), ord("9") + 1)]
    keys += [(f"F{n}", 0x70 + n - 1) for n in range(1, 13)]
    keys += [("Space", 0x20), ("Enter", 0x0D), ("Backspace", 0x08),
             ("Insert", 0x2D), ("Delete", 0x2E), ("Home", 0x24),
             ("End", 0x23), ("Page up", 0x21), ("Page down", 0x22)]
    return keys


KEY_TABLE = _key_table()
KEY_NAMES = tuple(name for name, _vk in KEY_TABLE)
_KEY_VK = dict(KEY_TABLE)

# What a Mac's keyboard calls the keys it names differently. For showing and
# saying only: a key is saved under its `KEY_TABLE` name on both systems.
_MAC_KEY_LABELS = {"Enter": "Return", "Backspace": "Delete",
                   "Insert": "Help", "Delete": "Forward Delete"}


def key_label(name):
    """The key `name` as this system's users know it."""
    return _MAC_KEY_LABELS.get(name, name) if _MAC else name

DEFAULT_COMBINATION = (("ctrl", "shift"), "Space")
# Control+Option is VoiceOver's modifier, and VoiceOver+Shift+Space is its
# mouse click, so the Mac's lock combination leaves Option out.
LOCK_DEFAULT_COMBINATION = ((("ctrl", "shift"), "L") if _MAC
                            else (("ctrl", "alt", "shift"), "Space"))


@dataclass(frozen=True)
class VoiceKey:
    kind: str = DOUBLE_CONTROL
    mods: tuple = DEFAULT_COMBINATION[0]
    key: str = DEFAULT_COMBINATION[1]

    @property
    def is_double_tap(self):
        return self.kind != COMBINATION

    def label(self):
        """"Double tap Control", or a combination as "Control+Shift+Space"."""
        if self.is_double_tap:
            return KIND_LABELS[self.kind]
        names = [label for name, label, _flag in MODIFIERS if name in self.mods]
        return "+".join(names + [key_label(self.key)])

    def press(self):
        """The action, worded to follow "from any app, "."""
        if self.is_double_tap:
            label = self.label()
            return label[0].lower() + label[1:]
        return "press " + self.label()

    def again(self):
        """Ending the recording."""
        if self.kind in (DOUBLE_CONTROL, DOUBLE_SHIFT):
            return "double tap it again"
        return "press it again" if self.kind == COMBINATION else "do it again"

    def same_as(self, other):
        """True if pressing one would also be pressing the other. Double taps
        of different kinds never are: the trigger tells a tap with a modifier
        held from one without."""
        if self.kind != other.kind:
            return False
        if self.kind != COMBINATION:
            return True
        return set(self.mods) == set(other.mods) and self.key == other.key

    def problem(self):
        """A sentence saying why this cannot be the voice key, or ""."""
        if self.is_double_tap:
            return ""
        if self.key not in _KEY_VK:
            return "Choose a key to press."
        if not any(m in self.mods for m in _STRONG_MODS):
            strong = [_MOD_LABEL[name] for name in _STRONG_MODS]
            listed = (", ".join(strong[:-1]) + " or " + strong[-1]
                      if len(strong) > 1 else strong[0])
            return (f"A key combination needs {listed} in it. Without one, it "
                    "would take that key away from every other program, "
                    "including your screen reader.")
        return ""

    def hotkey(self):
        """(RegisterHotKey modifier flags, virtual key) for a combination."""
        flags = MOD_NOREPEAT
        for name in self.mods:
            flags |= _MOD_FLAG.get(name, 0)
        return flags, _KEY_VK[self.key]


@dataclass(frozen=True)
class Role:
    """What a key is for: where it is saved, which kinds it may be, and what
    it is when nothing valid is saved."""
    kind_setting: Setting
    mods_setting: Setting
    key_setting: Setting
    kinds: tuple
    default: VoiceKey
    name: str           # spoken, "the voice key"


DEFAULT = (VoiceKey(COMBINATION, *DEFAULT_COMBINATION) if _MAC
           else VoiceKey())
LOCK_DEFAULT = VoiceKey(COMBINATION if _MAC else SHIFT_DOUBLE_CONTROL,
                        *LOCK_DEFAULT_COMBINATION)

VOICE = Role(settings.VOICE_KEY_KIND, settings.VOICE_KEY_MODS,
             settings.VOICE_KEY_NAME, KINDS, DEFAULT, "the voice key")
LOCK = Role(settings.LOCK_KEY_KIND, settings.LOCK_KEY_MODS,
            settings.LOCK_KEY_NAME, LOCK_KINDS, LOCK_DEFAULT,
            "the listen lock key")


def make(kind, mods, key, role=VOICE):
    """A VoiceKey from loose values, modifiers put in their written order."""
    kind = kind if kind in role.kinds else role.kinds[0]
    mods = tuple(name for name, _label, _flag in MODIFIERS
                 if name in (mods or ()))
    return VoiceKey(kind, mods, key if key in _KEY_VK else "")


def saved(role=VOICE, all_saved=None):
    """The role's saved key, or its default when what is saved is not a
    usable one. `all_saved` is `settings.read_all()`, when already read."""
    if all_saved is None:
        all_saved = settings.read_all()
    default = role.default
    kind = role.kind_setting.get(all_saved)
    mods = role.mods_setting.get(all_saved)
    key = role.key_setting.get(all_saved)
    voice_key = make(default.kind if kind is None else kind,
                     list(default.mods) if mods is None else mods,
                     default.key if key is None else key, role)
    return default if voice_key.problem() else voice_key


def as_settings(voice_key, role=VOICE):
    """{Setting: value} to save, in the form `saved` reads back."""
    return {role.kind_setting: voice_key.kind,
            role.mods_setting: list(voice_key.mods),
            role.key_setting: voice_key.key}


def unavailable(voice_key, role, taken, error, starting=False):
    """Why `voice_key` cannot be `role`'s key: another program holds it
    (`taken`), or the system refused it, `error` naming the system's own
    code ("Windows error 5"). `starting` adds what the refusal stops."""
    label = voice_key.label()
    if not taken:
        return f"Could not use {label} as {role.name} ({error})."
    stopped = ("voice cannot start" if role is VOICE
               else "the listen lock is not available")
    key_name = role.name.removeprefix("the ")
    tab = "Voice" if role is VOICE else "Listen lock"
    return (f"{label} is already used by another program"
            + (f", so {stopped}" if starting else "")
            + f". Choose a different {key_name} on the {tab} tab of App "
            "settings.")


def clash(voice_key, lock_key):
    """A sentence saying why these two cannot be used together, or ""."""
    if voice_key.same_as(lock_key):
        return (f"{lock_key.label()} is already the voice key. Choose a "
                "different listen lock key.")
    return ""
