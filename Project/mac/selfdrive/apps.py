"""The apps installed on a Mac, as `open_app` finds them, and the default
browser. The Mac counterpart of `win/selfdrive/apps.py`'s finding half.

Apps are the .app bundles in the folders Finder's Applications and Launchpad
show, named as Finder names them: its display name is in the user's language
("Systemeinstellungen") and hides the extension.
"""

import os
import shutil

from AppKit import NSURL, NSFileManager, NSWorkspace

from selfdrive import names


# Where apps are installed. Utilities is listed apart because the walk does
# not go inside a bundle, and the folders below it are not bundles.
_ROOTS = (
    "/Applications",
    "/Applications/Utilities",
    "/System/Applications",
    "/System/Applications/Utilities",
    "/System/Library/CoreServices/Applications",
    os.path.expanduser("~/Applications"),
)
# Folders inside a root that hold apps a level down, as Setapp and the
# Xcode tools do.
_NESTED_DEPTH = 2


def _bundles(root, depth=0):
    try:
        entries = sorted(os.listdir(root))
    except OSError:
        return
    for entry in entries:
        path = os.path.join(root, entry)
        if entry.endswith(".app"):
            yield path
        elif depth < _NESTED_DEPTH and os.path.isdir(path) \
                and not os.path.islink(path) and path not in _ROOTS:
            yield from _bundles(path, depth + 1)


def display_name(path):
    """What Finder calls the app at `path`."""
    name = NSFileManager.defaultManager().displayNameAtPath_(path)
    name = str(name) if name else os.path.basename(path)
    return name[:-4] if name.endswith(".app") else name


def installed():
    """(label, path) for every app installed, each path once."""
    found = []
    seen = set()
    for root in _ROOTS:
        for path in _bundles(root):
            real = os.path.realpath(path)
            if real in seen:
                continue
            seen.add(real)
            label = display_name(path)
            if not names.never_meant(label):
                found.append((label, path))
    return found


def find(name, limit=5):
    """Apps that might be what was asked for, best first, as (label, path,
    score) triples (`names.rank`). A command on the PATH is tried when no
    app matches."""
    results = names.rank(name, installed(), limit)
    if results:
        return results
    direct = shutil.which(name)
    if direct:
        return [(os.path.basename(direct), direct, 1.0)]
    return []


def default_browser_path():
    """The app that opens https links, or "" when macOS will not say."""
    url = NSWorkspace.sharedWorkspace().URLForApplicationToOpenURL_(
        NSURL.URLWithString_("https://example.com"))
    return str(url.path()) if url is not None else ""


def default_browser():
    """The name of the browser a link will open in, or None, for saying out
    loud."""
    path = default_browser_path()
    return display_name(path) if path else None
