"""Opening a web address in the user's own browser."""

import webbrowser

from applog import log
from chat.markdown import LINK_SCHEMES


def is_web_address(url):
    """Whether `url` is an address a browser opens: http, https or mailto.

    Anything else reaches the system's own handler, which on Windows is
    ShellExecute: a path, a `file:` URL or a UNC path would run a program
    rather than show a page."""
    return url.lower().startswith(LINK_SCHEMES)


def open_in_browser(url):
    """Open `url` in the default browser. False when it is not a web address
    (`is_web_address`) or no browser could be started, so the caller can give
    the address another way: the browser arriving is otherwise the only sign
    anything happened."""
    if not is_web_address(url):
        log(f"not opened, not a web address: {url[:200]!r}", name="browser")
        return False
    try:
        return bool(webbrowser.open(url))
    except Exception:  # noqa: BLE001 - see the comment below
        # Whatever the platform's launcher raises: the caller gives the
        # address another way, so no failure here is worth more than False.
        return False
