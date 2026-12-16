"""Opt-in diagnostic logs, one JSON line per record. The message stream log is
for telling whether a reply that lands in the wrong turn arrived that way from
the SDK or was rendered late by the app; `focus_log` uses the same writer for
focus and speech events.

Each record is one JSON line stamped with:
  - n    : sequence number across the run
  - mono : monotonic seconds, so gaps survive wall-clock changes
  - dt   : seconds since the previous record
plus whatever the engine adds (turn, seq, message ids, a text preview).

Files go to the app's logs folder (`paths.logs_dir`) beside crash.log, and
only the newest KEEP_FILES of each name are kept. Every failure is swallowed:
diagnostics must never take the conversation down.

Off by default, since it writes message previews to disk. Each log is turned
on by its own setting (App settings) or environment variable, "stream_log" and
CLAUDIO_STREAM_LOG for this one, where "0", "false", "off", "no" or empty
disable and anything else enables.
"""

import glob
import json
import os
import threading
import time


# Files kept per log name. Each window opens its own file at every launch.
KEEP_FILES = 20


def _default_enabled(setting, env_name):
    env = os.environ.get(env_name)
    if env is not None:
        return env.strip().lower() not in ("0", "false", "off", "no", "")
    try:
        import settings

        return (setting or settings.STREAM_LOG).get()
    except Exception:
        return False


def _create_default(name):
    """Create and open a new file of this log, returning (path, handle).

    One file per writer, so windows never interleave. The launch second and
    pid do not separate them alone: one process can open several windows in
    the same second (the background Claudio's launcher and Assistant), so a
    taken name gets a number, and the file is created exclusively so two
    writers can never share one."""
    try:
        from paths import logs_dir

        base = logs_dir()
    except Exception:
        base = os.path.expanduser("~")
    stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime())
    stem = os.path.join(base, f"{name}-{stamp}-{os.getpid()}")
    for number in range(1, 100):
        path = f"{stem}.jsonl" if number == 1 else f"{stem}-{number}.jsonl"
        try:
            return path, open(path, "x", encoding="utf-8")
        except FileExistsError:
            continue
    raise OSError(f"no free name for {stem}")


def _prune(folder, name):
    """Delete all but the newest KEEP_FILES of this log's files. A file another
    window still has open cannot be deleted, and is left for a later launch.
    The names carry their launch time, so they sort by age."""
    files = sorted(glob.glob(os.path.join(folder, f"{name}-*.jsonl")),
                   reverse=True)
    for old in files[KEEP_FILES:]:
        try:
            os.remove(old)
        except OSError:
            pass


class StreamLog:
    """Thread-safe, best-effort JSONL writer. `name` starts the file name;
    `setting` (a `settings.Setting`, `settings.STREAM_LOG` when None) and
    `env_name` say whether it starts enabled."""

    def __init__(self, path=None, enabled=None, name="stream",
                 setting=None, env_name="CLAUDIO_STREAM_LOG"):
        self._path_override = path
        self._name = name
        self.path = None       # set to the open file's path while enabled
        self._lock = threading.Lock()
        self._n = 0
        self._last_mono = None
        self._fh = None
        self.enabled = False
        initial = (_default_enabled(setting, env_name) if enabled is None
                   else bool(enabled))
        if initial:
            self.set_enabled(True)

    # ---- on/off ----------------------------------------------------------

    def set_enabled(self, value):
        """Turn logging on or off live. Turning on opens a fresh file; turning
        off closes it. Safe to call from the GUI thread while the engine thread
        is logging. Idempotent."""
        value = bool(value)
        with self._lock:
            if value == self.enabled:
                return
            if value:
                try:
                    if self._path_override:
                        path = self._path_override
                        self._fh = open(path, "a", encoding="utf-8")
                    else:
                        path, self._fh = _create_default(self._name)
                except OSError:
                    self._fh = None
                    return  # stay disabled if the file cannot be opened
                self.path = path
                if not self._path_override:
                    _prune(os.path.dirname(path), self._name)
                self._n = 0
                self._last_mono = None
                self.enabled = True
            else:
                self.enabled = False
                self._close_file()
                self.path = None

    # ---- writing ---------------------------------------------------------

    def event(self, ev, **fields):
        """Write one record. `ev` names the kind (turn_start, msg, turn_end,
        connect, ...); `fields` are merged in. Never raises."""
        if not self.enabled or self._fh is None:
            return
        try:
            mono = time.monotonic()
            with self._lock:
                self._n += 1
                dt = None if self._last_mono is None else round(mono - self._last_mono, 4)
                self._last_mono = mono
                rec = {
                    "n": self._n,
                    "mono": round(mono, 4),
                    "dt": dt,
                    "ev": ev,
                }
                rec.update(fields)
                self._fh.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
                self._fh.flush()
        except Exception:
            # Diagnostics must never break the conversation.
            pass

    def close(self):
        with self._lock:
            self._close_file()

    def _close_file(self):
        """Close the file. The caller holds the lock."""
        if self._fh is not None:
            try:
                self._fh.close()
            except OSError:
                pass
            self._fh = None
