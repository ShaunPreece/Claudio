"""The app's line-per-event logs, for debugging afterwards.

Self Drive's driving APIs report almost nothing useful (`SetForegroundWindow`,
`SendInput`), so `selfdrive.log` is how a run is debugged; other background
work with nothing to show the user, such as voice or signing in, passes its own
`name`. Written to the app's logs folder beside crash.log. Nothing depends on
it: if it cannot write, the caller carries on.

Each file is capped at `MAX_BYTES`. Past it, the file becomes `<name>.1.log`,
replacing the previous one, and a fresh file starts, so a log never holds more
than twice the cap.
"""

import os
import threading
import time


MAX_BYTES = 1_000_000

# Rotation renames the file, which must not race another thread's append.
_lock = threading.Lock()


def log(line, name="selfdrive"):
    try:
        from paths import logs_dir
        path = os.path.join(logs_dir(), f"{name}.log")
        # Milliseconds, so a line can be set against a screen reader's own
        # transcript (DevTools/voiceover_listen.py) to time what it said.
        now = time.time()
        stamped = (f"{time.strftime('%d %b %Y %H:%M:%S', time.localtime(now))}"
                   f".{int(now % 1 * 1000):03d} {line}\n")
        with _lock:
            try:
                if os.path.getsize(path) > MAX_BYTES:
                    os.replace(path, os.path.join(logs_dir(), f"{name}.1.log"))
            except OSError:
                pass
            with open(path, "a", encoding="utf-8") as handle:
                handle.write(stamped)
    except Exception:
        pass
