"""Opt-in diagnostic log of where focus goes in one window and what it announces,
for tracing something a screen reader reads that nobody asked it to.

Three sources, written to one file in the order they happen:
  - chat:     the conversation's own report (`ui.transcript_base`): every
              focus move between its controls, each key that reaches them,
              and every line it raises for the screen reader to speak.
  - app:      each focus move Python asks the conversation for.
  - winevent: every accessibility event the system hands a screen reader
              for this window, and every foreground change (the platform's
              `EventWatch`).

The chat half is what Claudio did; the event half is what the screen reader
was told. A difference between the two is the finding.

Off by default: the spoken lines include Claude's replies. Turned on by the
"focus_log" setting (App settings) or CLAUDIO_FOCUS_LOG. Typed characters are
never logged, only key names.

The platform supplies `EventWatch(root, write)`, which hands each event in the
window `root` to `write("winevent", fields)` from `start()` to `stop()`.
"""

import sys

import settings
from stream_log import StreamLog


if sys.platform == "win32":
    from win.focus_log import EventWatch
elif sys.platform == "darwin":
    from mac.focus_log import EventWatch
else:
    raise ImportError(f"No focus events for {sys.platform}: the Windows ones "
                      "are win/focus_log.py")


class FocusLog:
    """The focus log for one window. `attach` names the window once it has a
    handle; logging can be switched on and off before or after."""

    def __init__(self, enabled=None, path=None):
        self._writer = StreamLog(path=path, enabled=enabled, name="focus",
                                 setting=settings.FOCUS_LOG,
                                 env_name="CLAUDIO_FOCUS_LOG")
        self._root = None
        self._watch = None

    @property
    def enabled(self):
        return self._writer.enabled

    @property
    def path(self):
        return self._writer.path

    def attach(self, root_hwnd):
        self._root = root_hwnd
        self._sync_watch()

    def set_enabled(self, on):
        self._writer.set_enabled(on)
        self._sync_watch()

    def watch(self):
        """Start watching again if nothing could be watched before, as on a
        Mac until Accessibility is allowed partway through setup."""
        if self._watch is not None and getattr(self._watch, "failed", False):
            self._stop_watch()
        self._sync_watch()

    def event(self, source, fields):
        """Write one record from `source` ("chat", "app" or "winevent")."""
        self._writer.event(source, **fields)

    def close(self):
        self._stop_watch()
        self._writer.close()

    def _sync_watch(self):
        if self.enabled and self._root and self._watch is None:
            self._watch = EventWatch(self._root, self.event)
            self._watch.start()
        elif not self.enabled:
            self._stop_watch()

    def _stop_watch(self):
        if self._watch is not None:
            self._watch.stop()
            self._watch = None
