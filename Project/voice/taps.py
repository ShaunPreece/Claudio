"""The double taps that start voice and the listen lock (`voice.trigger`):
Control or Shift tapped twice, perhaps with the other held. Keys are Windows'
virtual-key codes, which each platform's watcher reports its keys as.
"""

from . import keys


# How quickly the two taps must follow each other, release of the first to
# press of the second, and how long a press may be held and still count as a
# tap. A held modifier is the start of a chord, not a tap.
TAP_GAP_S = 0.4
TAP_HOLD_S = 0.35

# A key still counted as held this long after its press is taken to have been
# released unseen, as happens on the secure desktop (a UAC prompt, the lock
# screen). Without this, one missed release would stop every double tap.
HELD_STALE_S = 10

VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_LSHIFT = 0xA0
VK_RSHIFT = 0xA1
VK_LCONTROL = 0xA2
VK_RCONTROL = 0xA3
CONTROL_KEYS = frozenset({VK_CONTROL, VK_LCONTROL, VK_RCONTROL})
SHIFT_KEYS = frozenset({VK_SHIFT, VK_LSHIFT, VK_RSHIFT})
# kind: (the key tapped, the key held down throughout)
TAPPED = {
    keys.DOUBLE_CONTROL: (CONTROL_KEYS, frozenset()),
    keys.DOUBLE_SHIFT: (SHIFT_KEYS, frozenset()),
    keys.SHIFT_DOUBLE_CONTROL: (CONTROL_KEYS, SHIFT_KEYS),
    keys.CONTROL_DOUBLE_SHIFT: (SHIFT_KEYS, CONTROL_KEYS),
}


class TriggerError(RuntimeError):
    """The keyboard could not be watched, so voice cannot be started."""


class KeyTaken(TriggerError):
    """The voice key is held by another program. Often a Claudio that is
    still exiting, so the caller tries again before saying so."""


# Each system's trigger says this when its watch fails in a way it does not
# expect, the details going to voice.log.
WATCH_FAILED = ("Claudio could not start watching the keyboard, so the voice "
                "key cannot be heard.")


class DoubleTap:
    """Turns a stream of key events into double-tap detections.

    A tap is the key pressed and released with no other key going down in
    between, and with exactly the `held` keys down throughout: none for a
    plain double tap, so Shift held makes a double tap of Control the lock
    key's and not the voice key's. Held keys auto-repeat their press, so a
    press of a key already down is ignored rather than counted again.
    """

    def __init__(self, tapped=CONTROL_KEYS, held=frozenset()):
        self._tapped = tapped
        self._held = held
        self._down_at = None      # when the key went down, while it is held
        self._chorded = False     # another key went down while it was held
        self._last_tap = None     # release time of a tap awaiting its partner
        self._others = {}         # other keys down: virtual key -> press time

    def feed(self, vk, down, at):
        """One key event; `at` is in seconds. True when it completes a double
        tap."""
        self._others = {k: t for k, t in self._others.items()
                        if at - t <= HELD_STALE_S}
        if vk not in self._tapped:
            if not down:
                self._others.pop(vk, None)
            elif vk not in self._others:
                self._others[vk] = at
                self._chorded = self._down_at is not None
                if vk not in self._held:
                    self._last_tap = None
            return False
        if down:
            if self._down_at is None:
                if (self._last_tap is not None
                        and at - self._last_tap > TAP_GAP_S):
                    self._last_tap = None
                self._down_at = at
                self._chorded = not self._holding()
            return False
        if self._down_at is None:
            return False
        held = at - self._down_at
        self._down_at = None
        if self._chorded or held > TAP_HOLD_S or not self._holding():
            self._last_tap = None
            return False
        if self._last_tap is not None:
            self._last_tap = None
            return True
        self._last_tap = at
        return False

    def _holding(self):
        """Exactly the keys this tap needs held are down, and nothing else."""
        down = set(self._others)
        if not self._held:
            return not down
        return bool(down) and down <= self._held
