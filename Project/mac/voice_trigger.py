"""macOS's watch on the voice key and the listen lock key (`voice.trigger`).

Each key is a combination, claimed as a Carbon hot key (`mac.hot_keys`) on
the main thread, which needs no permission. A Mac offers no double taps
(`voice.keys`): watching for one needs a permission a combination does not,
and a double tap of Control is macOS's own Dictation shortcut, which many
users have on.
"""

import threading
import traceback

from applog import log
from voice import keys
from voice.taps import KeyTaken, TriggerError

from . import hot_keys, main_thread


class Trigger:
    """Calls `on_trigger()` each time the voice key is pressed, and
    `on_lock()` for the listen lock key when there is one, each on a thread
    of its own. The caller marshals to its own thread."""

    def __init__(self, on_trigger, voice_key=keys.DEFAULT, on_lock=None,
                 lock_key=None):
        # The key, role and handler of each watch, by its name.
        self._watches = {"voice": (voice_key, keys.VOICE, on_trigger)}
        if on_lock is not None and lock_key is not None:
            self._watches["lock"] = (lock_key, keys.LOCK, on_lock)
        self.lock_error = None
        self._error = None
        # Whether the voice key was refused as held by another program.
        self._taken = False
        self._held = []

    def start(self):
        main_thread.on_main(self._claim_combinations)
        if self._error is not None:
            self._release()
            raise (KeyTaken if self._taken else TriggerError)(self._error)

    def stop(self):
        """Safe to call more than once."""
        self._release()

    def _drop(self, name, why):
        """The voice key failing stops voice; the lock key failing stops
        only the lock."""
        if name == "voice":
            self._error = why
        else:
            self.lock_error = why
            self._watches.pop(name, None)

    def _release(self):
        held, self._held = self._held, []
        if held:
            try:
                main_thread.on_main(lambda: [key.release() for key in held])
            except TimeoutError:
                log("voice key: the main thread did not answer, so a key "
                    "combination is still held", name="voice")

    def _claim_combinations(self):
        for name, (key, role, _handler) in list(self._watches.items()):
            held = hot_keys.claim(*key.hotkey(),
                                  lambda name=name: self._pressed(name))
            if isinstance(held, hot_keys.HotKey):
                self._held.append(held)
            else:
                self._taken = self._taken or (name == "voice"
                                              and held == hot_keys.EXISTS)
                self._drop(name, taken_message(key, held, starting=True,
                                               role=role))

    def _pressed(self, name):
        # Off the main thread, so a handler never holds up the app.
        threading.Thread(target=self._fire, args=(name,), name="voice-key",
                         daemon=True).start()

    def _fire(self, name):
        watch = self._watches.get(name)
        if watch is None:
            return
        _key, role, handler = watch
        try:
            handler()
        except Exception:
            # The watch must outlive a broken handler, or voice goes dead.
            log(f"{role.name} handler failed: " + traceback.format_exc(),
                name="voice")


def taken_message(voice_key, status, starting=False, role=keys.VOICE):
    return keys.unavailable(voice_key, role, status == hot_keys.EXISTS,
                            f"macOS error {status}", starting)


def probe(voice_key, role=keys.VOICE):
    """None if macOS would give this combination to Claudio now, otherwise
    a sentence saying why not. Claimed and released at once, on the main
    thread."""
    def check():
        held = hot_keys.claim(*voice_key.hotkey(), lambda: None)
        if isinstance(held, hot_keys.HotKey):
            held.release()
            return None
        return taken_message(voice_key, held, role=role)

    try:
        return main_thread.on_main(check)
    except TimeoutError:
        return f"Could not check {voice_key.label()}: Claudio is busy."
