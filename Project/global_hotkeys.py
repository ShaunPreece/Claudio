"""Keys that answer from any app, so the user can reply to Self Drive or a
spoken approval without leaving the app in front. Answering in the Claudio
window would mean leaving that app, and coming back changes its state: focus
rings move, selections drop and on-blur validation fires.

The platform supplies, for keys on one modifier chord:
  - `CHORD_NAME`: the chord's modifiers as spoken, "control, windows,
    shift", with commas so a synthesiser does not run them into one word.
  - `HotkeyError`: raised by `start` when any key could not be claimed,
    naming the ones that failed. A run must not start with a dead key.
  - `Hotkeys(on_press, bindings, key_names, purpose)`: `bindings` maps each
    action to its key's virtual-key code on the chord, `key_names` gives
    each action's spoken chord, and `purpose` is the sentence that ends the
    error when one is taken. `start()` claims the keys and starts calling
    `on_press(action)`, on a thread of its own, so the caller marshals;
    `stop()` lets them go and is safe to call more than once.
"""

import sys


if sys.platform == "win32":
    from win.global_hotkeys import CHORD_NAME, HotkeyError, Hotkeys
elif sys.platform == "darwin":
    from mac.global_hotkeys import CHORD_NAME, HotkeyError, Hotkeys
else:
    raise ImportError(f"No keys that work from any app on {sys.platform}: the "
                      "Windows ones are win/global_hotkeys.py")
