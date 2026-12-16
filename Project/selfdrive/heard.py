"""What a target has announced, held between two tool calls.

Each system's listener (`ReaderListener` aside, the one behind
`Channel.listen`) hears announcements its own way and keeps them here, oldest
first, so each tool result carries what was said since the one before.
Shared by every system, so nothing here touches one.
"""

import collections
import threading
import time

from applog import log


# How much of one announcement is kept, and how many are held between two
# tool calls. A live region that streams text would otherwise fill a result.
TEXT_LIMIT = 500
_HELD = 40

# After an action (`take_settled`): how long the target is given to start
# speaking, how long it must then be quiet for its announcement to count as
# finished, and the most the whole wait may take. Picked, not measured; the
# trace logs when each settled take ended, to tune them against.
_FIRST_WITHIN = 1.0
_QUIET_AFTER = 0.4
_SETTLE_MOST = 3.0


class Heard:
    """The announcements kept so far. A listener calls `_keep` from whatever
    thread its system delivers on; the drive calls `take` or `take_settled`
    from its own."""

    def __init__(self):
        self._heard = collections.deque(maxlen=_HELD)
        self._lock = threading.Lock()
        self._arrived = threading.Condition(self._lock)
        self._last_at = 0.0

    def take(self):
        with self._lock:
            heard = list(self._heard)
            self._heard.clear()
        return heard

    def take_settled(self):
        """`take`, once the target has had `_FIRST_WITHIN` to start speaking
        and, if it has, has been quiet for `_QUIET_AFTER`.

        An app answers a refresh or a save a moment after the keystroke
        returns. Taken at once, that answer lands in the NEXT result, after
        the model has already planned a wait for something the user has heard.
        """
        began = time.monotonic()
        with self._arrived:
            while True:
                now = time.monotonic()
                if self._heard:
                    end = min(self._last_at + _QUIET_AFTER,
                              began + _SETTLE_MOST)
                else:
                    end = began + _FIRST_WITHIN
                if now >= end:
                    break
                self._arrived.wait(end - now)
            heard = list(self._heard)
            self._heard.clear()
        if heard:
            log(f"announcements: {len(heard)} settled after "
                f"{time.monotonic() - began:.2f}s")
        return heard

    def _keep(self, text):
        text = " ".join((text or "").split())[:TEXT_LIMIT]
        if not text:
            return
        with self._lock:
            # A live region often fires more than once for one change.
            if self._heard and self._heard[-1] == text:
                return
            self._heard.append(text)
            self._last_at = time.monotonic()
            self._arrived.notify_all()
