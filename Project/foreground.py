"""Other apps' windows and this app's own, as the system puts them in front.

A handle is what the platform gives for a top-level window: a window on
Windows, an app on a Mac, where activation is per app.

The platform supplies:
  - `front_window()`: (handle, pid, title) of what is in front, or None.
  - `window_exists(handle)`: whether it is still open.
  - `nearest_front(handles)`: the one of `handles` nearest the front, so
    the one most recently in front, or None if none is open.
  - `window_title(handle)`: its title now, or "". A Mac app's is its name.
  - `process_name(pid)`: the program's executable name in lower case, or "".
  - `default_browser()`: the executable name that opens https links, as
    `process_name` gives it, or "" when the system will not say.
  - `windows_of(executable)`: {handle: title} of the open windows of every
    process with that executable name, as `process_name` gives it.
  - `SHELL_PROCESSES`: the system's own programs that can take the front
    while another app starts, such as an app switcher.
  - `bring_forward(handle)`: bring it to the front past whatever holds the
    front, and say whether it arrived. A window already in front, or with a
    dialog of its own in front, has arrived. Blocks; never on the UI thread.
  - `raise_window(handle)`: `bring_forward`, then the keyboard into the page
    when it is a browser. (landed, a line for the log or None).
  - `let_any_take_front()`: let whichever process opens a window next take
    the front, for one opened on this process's behalf by a process it
    cannot name. Only while this process is in front.
  - `bring_own_forward(window)`: `bring_forward` for a wx window of this
    process. Blocks; never on the UI thread.
  - `activate(window)`: on the UI thread, take the front for a window this
    app may raise, such as one the user asked for.
  - `set_listed(listed)`: on the UI thread, whether this process is listed
    among the apps to switch to. The background Claudio is listed only
    while one of its windows is open.
  - `make_way()`: on the UI thread, stop this app's windows floating above
    other apps', so a window another process opens next, such as the
    system's prompt for a permission, can come in front. Returns what is on
    screen now, for `bring_new_forward`.
  - `bring_new_forward(before)`: on the UI thread, bring forward a window
    another app has opened since `make_way` gave `before`, and say whether
    there was one. Does not wait: called again until one comes.
  - `own_handle(window)`: the handle `front_window` gives while the wx
    window `window` is in front, by which the window knows itself in
    requests from other Claudio processes.
"""

import sys


if sys.platform == "win32":
    from win.foreground import (
        SHELL_PROCESSES,
        activate,
        bring_forward,
        bring_new_forward,
        bring_own_forward,
        default_browser,
        front_window,
        let_any_take_front,
        make_way,
        nearest_front,
        own_handle,
        process_name,
        raise_window,
        set_listed,
        window_exists,
        window_title,
        windows_of,
    )
elif sys.platform == "darwin":
    from mac.foreground import (
        SHELL_PROCESSES,
        activate,
        bring_forward,
        bring_new_forward,
        bring_own_forward,
        default_browser,
        front_window,
        let_any_take_front,
        make_way,
        nearest_front,
        own_handle,
        process_name,
        raise_window,
        set_listed,
        window_exists,
        window_title,
        windows_of,
    )
else:
    raise ImportError(f"No foreground for {sys.platform}: the Windows one is "
                      "win/foreground.py")
