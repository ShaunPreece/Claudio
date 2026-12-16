"""Holding a step until the user's screen reader has stopped speaking.
Each system's listener (`system.ReaderListener`) keeps `last_sound`, the
moment it last heard the reader; this decides when that is long enough ago.
"""

import time

from applog import log

from .waiting import LONGEST_SECONDS


# The most a single step is held, the same cap as every other Self Drive
# wait. Only a reader that never reads as silent reaches it: a reader reading
# a whole page is long speech a demo keeps, and the stop key ends the wait at
# any poll.
LONGEST = float(LONGEST_SECONDS)
POLL = 0.05


def wait_until_quiet(listener, quiet_for, since=None, check=None,
                     clock=time.monotonic, sleep=time.sleep, longest=LONGEST):
    """Return once the reader has been silent for `quiet_for`, or after
    `longest`.

    Silence counts from the later of its last sound and `since`, the end of
    the last action: a reader takes a moment to start describing what an
    action did, and a step sent straight behind it must not take that moment
    for silence. `check` is called on every poll and may raise to stop the
    wait, as the stop key does. Returns the seconds waited.
    """
    start = clock()
    while True:
        now = clock()
        quiet_from = max(listener.last_sound, since or 0.0)
        if now - quiet_from >= quiet_for:
            return now - start
        if now - start >= longest:
            log(f"reader audio: still sounding after {longest:.0f}s, "
                f"carrying on")
            return now - start
        if check is not None:
            check()
        sleep(POLL)
