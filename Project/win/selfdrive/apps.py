"""Finding and starting an application by the name a person would say.

Two indexes, the same lists the Start search uses: the Start Menu folders and
shell:AppsFolder. BOTH ARE NEEDED. A Store app such as Paint has no shortcut
in the Start Menu, and the Apps folder gives an AppUserModelID, which carries
none of a shortcut's working directory, arguments or elevation. The names
are matched by `selfdrive.names`.
"""

import ctypes
import os
import shutil
import time
from ctypes import wintypes
from typing import NamedTuple

from applog import log as _log
from selfdrive import names


# How long, in seconds, a program started or a link opened is given to show
# its window.
WINDOW_WAIT = 20


def _roots():
    return [
        os.path.join(os.environ.get("ProgramData", ""),
                     r"Microsoft\Windows\Start Menu\Programs"),
        os.path.join(os.environ.get("AppData", ""),
                     r"Microsoft\Windows\Start Menu\Programs"),
    ]


def _store_apps():
    """Everything in the Apps folder, as (label, AppUserModelID) pairs.

    [] on any failure, logged: the Start Menu index still works without it.
    """
    try:
        import win32com.client

        folder = win32com.client.Dispatch("Shell.Application").NameSpace(
            "shell:AppsFolder"
        )
        return [(item.Name, item.Path) for item in folder.Items()]
    except Exception as exc:
        _log(f"could not read the Apps folder: {type(exc).__name__}: {exc}")
        return []


def find(name, limit=5):
    """Shortcuts that might be what was asked for, best first.

    Returns (label, path, score) triples. The score lets the caller ask rather
    than pick when two matches are close.
    """
    shortcuts = []
    for root in _roots():
        if not root or not os.path.isdir(root):
            continue
        for folder, _dirs, files in os.walk(root):
            for entry in files:
                if not entry.lower().endswith((".lnk", ".url")):
                    continue
                label = os.path.splitext(entry)[0]
                if names.never_meant(label):
                    continue
                shortcuts.append((label, os.path.join(folder, entry)))

    # The indexes overlap, and a shortcut wins: it carries its own working
    # directory, arguments and elevation.
    seen = {names.name_key(label) for label, _path in shortcuts}
    for label, aumid in _store_apps():
        key = names.name_key(label)
        if key in seen or names.never_meant(label):
            continue
        seen.add(key)
        shortcuts.append((label, aumid))

    results = names.rank(name, shortcuts, limit)
    if results:
        return results

    # In neither index: try the PATH, as the Run box does.
    direct = shutil.which(name) or shutil.which(f"{name}.exe")
    if direct:
        return [(os.path.splitext(os.path.basename(direct))[0], direct, 1.0)]
    return []


def start(path):
    """Launch a shortcut, an executable or a Store app, and return once Windows
    has accepted it.

    `os.startfile` honours a shortcut's working directory, arguments and
    elevation. ANYTHING THAT IS NOT A FILE IS TAKEN AS A STORE APP'S
    AppUserModelID and started under shell:AppsFolder, so a web address must
    go through `open_address` instead.
    """
    if not os.path.exists(path):
        os.startfile(f"shell:AppsFolder\\{path}")
        return
    os.startfile(path)


def open_address(url):
    """Open a web address in the user's own default browser, chosen by the
    shell.

    ONLY HTTP AND HTTPS. ShellExecute runs whatever an address names: a
    `file:` address starts the program it points at, and a protocol handler
    such as `search-ms:` runs its own, with nothing asked of the user.
    """
    if not names.is_web_address(url):
        raise ValueError(f"not a web address: {url}")
    os.startfile(url)


_shlwapi = ctypes.WinDLL("shlwapi")
_shlwapi.AssocQueryStringW.argtypes = [
    wintypes.DWORD, wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR,
    wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
_shlwapi.AssocQueryStringW.restype = ctypes.c_long
_ASSOCF_IS_PROTOCOL = 0x1000
_ASSOCSTR_EXECUTABLE = 2


def default_browser_path():
    """The executable that opens https links, or "" if Windows will not say.

    FOR NAMING AND RECOGNISING THE BROWSER, not for launching: the shell
    picks the browser. AssocQueryString answers with the browser the user
    chose, not whatever last claimed the file association.
    """
    size = wintypes.DWORD(1024)
    path = ctypes.create_unicode_buffer(size.value)
    if _shlwapi.AssocQueryStringW(_ASSOCF_IS_PROTOCOL, _ASSOCSTR_EXECUTABLE,
                                  "https", None, path, ctypes.byref(size)):
        return ""
    return path.value


def default_browser():
    """The name of the browser a link will open in, or None if unreadable,
    for saying out loud."""
    exe = default_browser_path()
    return app_name(exe) if exe else None


# PROCESS_QUERY_LIMITED_INFORMATION: unlike the full query right, granted for
# higher-integrity processes, so an elevated window or Narrator can still be
# identified.
_QUERY_LIMITED = 0x1000


def image_path(pid):
    """The executable a process runs, in lower case, or "" if it cannot be
    read."""
    import win32api
    import win32process

    handle = None
    try:
        handle = win32api.OpenProcess(_QUERY_LIMITED, False, pid)
        return win32process.GetModuleFileNameEx(handle, 0).lower()
    except Exception:
        return ""
    finally:
        if handle is not None:
            win32api.CloseHandle(handle)


def process_name(pid):
    """A process's executable name in lower case, or "" if it cannot be read."""
    return os.path.basename(image_path(pid))


def process_running(exe):
    """Is a process with this executable name running?"""
    import win32process

    exe = exe.lower()
    return any(process_name(pid) == exe for pid in win32process.EnumProcesses())


def processes_running(names):
    """Which of `names`, executable names in lower case, are running, from one
    pass over the process list."""
    import win32process

    return {name for name in map(process_name, win32process.EnumProcesses())
            if name in names}


def app_name(exe):
    """What a program calls itself: its version information's description,
    or the file name when it has none."""
    return _file_description(exe) or os.path.splitext(os.path.basename(exe))[0]


def _file_description(exe):
    """"Google Chrome" out of chrome.exe. None if it cannot be read."""
    try:
        import win32api

        info = win32api.GetFileVersionInfo(exe, r"\VarFileInfo\Translation")
        lang, codepage = info[0]
        return win32api.GetFileVersionInfo(
            exe,
            rf"\StringFileInfo\{lang:04x}{codepage:04x}\FileDescription",
        )
    except Exception:
        return None


def window_titles():
    """Every visible window with a title, as {handle: title}."""
    import win32gui

    return {hwnd: win32gui.GetWindowText(hwnd) for hwnd in _visible_windows()}


class Shown(NamedTuple):
    """A window a program showed, and whether it took the foreground.

    WINDOWS CAN REFUSE THE FOREGROUND to a process the user did not just
    interact with, so a browser asked for a link while another app is in
    front may open its window BEHIND that app. The window is there and the
    handle is good, but anything that works on "the window in front" is then
    working on the wrong one, so the caller has to be told which it got.
    """

    hwnd: int
    in_front: bool


def wait_for_shown_window(before, was_front, timeout: float = WINDOW_WAIT, poll=0.4,
                          ignore_pid=None):
    """Wait for the window a running program showed, and return it as a
    `Shown`, or None: a link opened in a browser, or an app's window opened
    from its tray icon.

    `before` is a {handle: title} map from `window_titles`.

    THE WINDOW MAY ALREADY EXIST. A browser that is already running opens a
    link in a new TAB, so no new window appears, and with it already in front
    the foreground does not change either; only the title does. A tray icon
    may bring forward a window that was already open.

    Three signals, most trusted first: the window in front changed what it is
    showing, a different window came forward, or a new window appeared.

    `ignore_pid` is a process whose windows never count. Pressing a tray icon
    makes the shell put up a tooltip, a new titled window that is not the
    app's.
    """
    import win32gui
    import win32process

    def ours(hwnd):
        return (ignore_pid is not None and
                win32process.GetWindowThreadProcessId(hwnd)[1] == ignore_pid)

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        time.sleep(poll)
        front = win32gui.GetForegroundWindow()
        if front and win32gui.IsWindowVisible(front) and not ours(front):
            title = win32gui.GetWindowText(front)
            if title and (front != was_front or title != before.get(front)):
                return Shown(front, True)
        titles = {hwnd: title for hwnd, title in window_titles().items()
                  if not ours(hwnd)}
        # A new window is only in front if it actually took the foreground;
        # a denied foreground change leaves it behind.
        for hwnd in titles:
            if hwnd not in before:
                return Shown(hwnd, hwnd == win32gui.GetForegroundWindow())
        # Opened in a window it did NOT bring forward. Looked for only once
        # no window is new: a title can change on its own, such as a player's
        # current track.
        for hwnd, title in titles.items():
            if title != before[hwnd] and hwnd != was_front:
                return Shown(hwnd, False)
    return None


def wait_for_new_window(before, timeout: float = WINDOW_WAIT, poll=0.4):
    """Wait for a window that was not there before, and return its handle.

    `before` is a snapshot taken before the launch, so a window already open
    is never mistaken for the new one.
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        time.sleep(poll)
        for hwnd in _visible_windows():
            if hwnd not in before:
                return hwnd
    return None


def _visible_windows():
    import win32gui

    from .windows import on_screen

    found = []

    def visit(hwnd, _):
        if on_screen(hwnd) and win32gui.GetWindowText(hwnd):
            found.append(hwnd)

    win32gui.EnumWindows(visit, None)
    return found
