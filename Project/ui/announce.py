"""Speech through the user's screen reader, for lines a window says without
writing them: replies, statuses, search results. Heard only while the window
is in front.

`sink(parent, sizer, name, on_destroy=None)` gives an object whose
`say(text, processing=ALL, activity="claudio")` speaks one line. ALL queues
it behind what is being read; MOST_RECENT is for short lines that a newer one
should replace. `activity` names the kind of line, so a reader that sorts
notifications can tell them apart. Nothing is said once `parent` is
destroyed, and `on_destroy` runs first then, for the owner's own teardown,
such as a timer that would otherwise say something more.

`late_sink(dialog, sizer, name)` is the same, made at the first line said
rather than at once: for a dialog whose text is read as it opens.

`hush()` drops the lines this sink has said that are still waiting to be
read, where the platform holds them rather than the screen reader.

The platform supplies `sink(parent, sizer, name, on_destroy)`, returning an
object with `say(text, processing, activity)`, where `processing` is
"queued" or "latest", and `hush()`.
"""

import sys


if sys.platform == "win32":
    from win.announce import sink as _platform_sink
elif sys.platform == "darwin":
    from mac.announce import sink as _platform_sink
else:
    raise ImportError(f"No screen reader speech for {sys.platform}: the "
                      "Windows one is win/announce.py")


ALL = "queued"
MOST_RECENT = "latest"


class _Sink:
    def __init__(self, platform_sink):
        self._sink = platform_sink

    def say(self, text, processing=ALL, activity="claudio"):
        return self._sink.say(text, processing, activity)

    def hush(self):
        self._sink.hush()


def sink(parent, sizer, name, on_destroy=None):
    return _Sink(_platform_sink(parent, sizer, name, on_destroy))


class _LateSink:
    """THE SINK IS READ AS DIALOG TEXT where it sits straight on a dialog. It
    is a static named after the dialog, and a screen reader reading a
    dialog's text as it opens reads its name too, so made up front the title
    is heard again among the text."""

    def __init__(self, dialog, sizer, name):
        self._where = (dialog, sizer, name)
        self._sink = None

    def say(self, text, processing=ALL, activity="claudio"):
        dialog, sizer, name = self._where
        if not dialog:
            return
        if self._sink is None:
            self._sink = sink(dialog, sizer, name)
            dialog.Layout()
        self._sink.say(text, processing, activity)


def late_sink(dialog, sizer, name):
    return _LateSink(dialog, sizer, name)
