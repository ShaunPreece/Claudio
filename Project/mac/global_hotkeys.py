"""macOS's keys that answer from any app (`global_hotkeys`): Carbon hot keys
(`mac.hot_keys`) on Control+Command+Shift, the Mac's counterpart of Windows'
Control+Windows+Shift."""

import threading

from applog import log as _log

from . import hot_keys, main_thread


CHORD_NAME = "control, command, shift"
# Windows' MOD_CONTROL | MOD_SHIFT | MOD_WIN, which `hot_keys` translates.
_CHORD = 0x0002 | 0x0004 | 0x0008


class HotkeyError(RuntimeError):
    pass


class Hotkeys:
    """Claimed and released on the main thread, where Carbon delivers a
    press; `on_press` is then called on a thread of its own, as the
    platform's contract says, so the main thread never waits on it."""

    def __init__(self, on_press, bindings, key_names, purpose):
        self._on_press = on_press
        self._bindings = dict(bindings)
        self._key_names = key_names
        self._purpose = purpose
        self._held = []

    def start(self):
        error = main_thread.on_main(self._claim)
        if error is not None:
            raise HotkeyError(error)

    def stop(self):
        held, self._held = self._held, []
        if held:
            try:
                main_thread.on_main(lambda: [key.release() for key in held])
            except TimeoutError:
                _log("hotkeys: the main thread did not answer, so keys are "
                     "still held")

    def _claim(self):
        taken = []
        for action, vk in sorted(self._bindings.items()):
            held = hot_keys.claim(_CHORD, vk,
                                  lambda action=action: self._pressed(action))
            if isinstance(held, hot_keys.HotKey):
                self._held.append(held)
            else:
                taken.append(self._key_names.get(action, action))
        if not taken:
            return None
        for key in self._held:
            key.release()
        self._held = []
        return ("Another program is already using " + ", ".join(taken)
                + ". " + self._purpose)

    def _pressed(self, action):
        threading.Thread(target=self._call, args=(action,),
                         name="hotkey-press", daemon=True).start()

    def _call(self, action):
        try:
            self._on_press(action)
        except Exception as exc:
            _log(f"hotkeys: {action} handler failed: "
                 f"{type(exc).__name__}: {exc}")
