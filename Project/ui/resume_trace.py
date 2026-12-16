"""One line per step of continuing a previous conversation, timed from the
keypress, in resume.log.

The steps run across the GUI thread, a worker thread, the transcript and the CLI,
and a stall between them cannot be seen from outside the window: each part
alone takes hundredths of a second. A gap between two
lines here is where to look. It costs a line per step and nothing else: no
timers, no threads, and nothing is read back by the app.
"""

import time

from applog import log


_started = None
# The two things a resume waits on, which finish in either order: the old
# conversation on screen, and the new CLI connected. The run is over when both
# are, and not before, since either one can be the slow half.
DRAWN = "drawn"
READY = "ready"
_outstanding = set()


def begin(what):
    """Start the clock. `what` names the route in, since the Sessions dialog
    and Continue last conversation do different amounts of work before the
    load starts."""
    global _started, _outstanding
    _started = time.monotonic()
    _outstanding = {DRAWN, READY}
    log(f"--- {what}", name="resume")


def mark(step):
    """Note a step, with the seconds since `begin`. Silent if nothing has
    begun, so a stray call from another path writes nothing."""
    if _started is None:
        return
    log(f"{time.monotonic() - _started:6.2f}s  {step}", name="resume")


def finished(part, step):
    """One of the two halves is over. The clock stops when both are, so
    nothing that happens afterwards writes into this resume's run."""
    global _started
    if _started is None:
        return
    mark(step)
    _outstanding.discard(part)
    if not _outstanding:
        mark("--- both halves are over")
        _started = None
