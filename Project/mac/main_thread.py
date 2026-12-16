"""Work that AppKit or Carbon allows only on the main thread, run there from
any thread.

The main thread runs wx's loop, which is AppKit's run loop, so work posted
through PyObjC's `AppHelper.callAfter` runs between wx's own events.
"""

import threading


# How long a caller waits for the main thread before giving up on it.
_WAIT_S = 5


def on_main(work):
    """`work()` on the main thread, waited for, its result returned or its
    exception raised here. Raises TimeoutError when the main thread does not
    run it within `_WAIT_S`."""
    if threading.current_thread() is threading.main_thread():
        return work()
    from PyObjCTools import AppHelper

    done = threading.Event()
    outcome = {}

    def run():
        try:
            outcome["value"] = work()
        except BaseException as exc:
            outcome["error"] = exc
        finally:
            done.set()

    AppHelper.callAfter(run)
    if not done.wait(_WAIT_S):
        raise TimeoutError("the main thread did not answer")
    if "error" in outcome:
        raise outcome["error"]
    return outcome.get("value")
