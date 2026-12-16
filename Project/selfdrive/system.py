"""What the system supplies a drive. Everything else in this package is shared.

The platform supplies:
  - `ActingChannel()`: a `channel.Channel` that reads the desktop and acts
    in it for real.
  - `RehearsalChannel()`: one that reads the same way and acts on nothing
    (`channel.Rehearsal`).
  - `parse_key(key)`: a key as Claude names it, "ctrl+shift+s", read as
    (modifier key codes, key code) in the codes of `keys`. Raises
    `channel.ChannelError` for a key it cannot read. The acting channel sends
    keys by the same reading, so a key is judged as the key it sends.
  - `find_app(name, limit=5)`: installed apps that might be what `name` asked
    for, best first, as (label, path, score) from `names.rank`. The path is
    what `ActingChannel().launch` takes.
  - `default_browser()`: the default browser's name as the user knows it, or
    None when the system will not say.
  - `PresenceWatcher(on_user_input, watch_keys=True)`: calls
    `on_user_input(what)`, "keyboard" or "mouse", on a thread of its own,
    when the user's own keys or mouse are used, told from the drive's input.
    `start()` raises RuntimeError when it cannot watch; `stop()`.
  - `ReaderListener()`: listens to the screen reader's audio, `start()` and
    `stop()`, for `wait_until_quiet`.
  - `wait_until_quiet(listener, since=None, check=None)`: block until the
    screen reader has stopped speaking, calling `check()` while waiting.
"""

import sys


if sys.platform == "win32":
    from win.selfdrive.apps import default_browser
    from win.selfdrive.apps import find as find_app
    from win.selfdrive.desktop import RehearsalChannel
    from win.selfdrive.native import NativeChannel as ActingChannel
    from win.selfdrive.native import parse_key
    from win.selfdrive.presence import Watcher as PresenceWatcher
    from win.selfdrive.reader_audio import Listener as ReaderListener
    from win.selfdrive.reader_audio import wait_until_quiet
elif sys.platform == "darwin":
    from mac.selfdrive.apps import default_browser
    from mac.selfdrive.apps import find as find_app
    from mac.selfdrive.desktop import RehearsalChannel
    from mac.selfdrive.keyboard import parse_key
    from mac.selfdrive.native import NativeChannel as ActingChannel
    from mac.selfdrive.presence import Watcher as PresenceWatcher
    from mac.selfdrive.reader_audio import Listener as ReaderListener
    from mac.selfdrive.reader_audio import wait_until_quiet
else:
    raise ImportError(f"No Self Drive on {sys.platform}: the Windows half is "
                      "win/selfdrive/")
