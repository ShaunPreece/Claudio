"""Opens setup's permissions step (`ui.permission_setup`) on its own, to
hear the dialogs read: the steps the Mac would show for every feature on,
with their real text, but stand-ins for the requests, so nothing is asked
of macOS or granted. The waiting dialog's stand-in counts as switched on
after 5 seconds.

Run it with Claudio Dev's interpreter, so macOS names it Claudio Dev
rather than Python, which VoiceOver announces as launching:
    "$HOME/Applications/Claudio Dev.app/Contents/MacOS/python" \
        DevTools/permission_setup_check.py
"""

import os
import sys
import time
from dataclasses import replace


sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "Project"))

import wx  # noqa: E402

from mac import permissions  # noqa: E402
from ui.permission_setup import PermissionSetup  # noqa: E402


def stand_in(step):
    started = []

    def granted():
        if not step.in_settings:
            return None
        return bool(started) and time.monotonic() - started[0] >= 5

    return replace(step, granted=granted,
                   ask=lambda: started.append(time.monotonic()),
                   offered=lambda: None)


def as_if_new():
    """Every check answers as for an app macOS has never seen, so every
    step is shown whatever this Python has been given."""
    from types import SimpleNamespace

    import Quartz

    not_given = SimpleNamespace(get=lambda: False, save=lambda value: None)
    permissions._microphone_status = lambda: permissions._NOT_DETERMINED
    permissions.stop_reader_permission = SimpleNamespace(
        granted=lambda: False, ask=lambda: None)
    permissions.settings = SimpleNamespace(
        READER_AUDIO_ALLOWED=not_given, READER_AUDIO_OFFERED=not_given,
        STOP_READER_OFFERED=not_given)
    Quartz.CGPreflightScreenCaptureAccess = lambda: False
    permissions._listen_events = lambda: SimpleNamespace(
        CGPreflightListenEventAccess=lambda: False,
        CGRequestListenEventAccess=lambda: None)


def main():
    app = wx.App()
    as_if_new()
    makers = (permissions._microphone, permissions._accessibility,
              permissions._reader_audio, permissions._documents,
              permissions._screen_capture, permissions._input_monitoring)
    steps = [stand_in(make()) for make in makers]
    frame = wx.Frame(None, title="Permissions check")
    frame.Show()
    # Started from a shell, the app is not made active, and the first
    # dialog would open behind whatever is in front.
    from AppKit import NSApplication

    NSApplication.sharedApplication().activateIgnoringOtherApps_(True)

    def finished(done, later):
        print("Done:", done)
        print("Later:", later)
        frame.Destroy()

    PermissionSetup(frame, steps, finished).start()
    app.MainLoop()


if __name__ == "__main__":
    main()
