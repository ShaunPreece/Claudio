"""The version line shown to the user: version.py plus a build stamp. An
installed build reads the date and git hash the build script baked into
_build_info.py; running from source is marked "dev" with the checkout's
current git hash.
"""

import os
import subprocess
import sys

from child_processes import NO_WINDOW
from version import __version__


def _build_info():
    """Return (build_date, git_hash) baked in at build time, or (None, None) when
    running from source."""
    # The stamp is written into the source tree and stays there after a build,
    # so outside a frozen app it describes the last build, not this code.
    if not getattr(sys, "frozen", False):
        return None, None
    try:
        import _build_info as bi  # written by the build script into this folder
        return getattr(bi, "BUILD_DATE", None), getattr(bi, "GIT_HASH", None)
    except ImportError:
        return None, None


def live_git_hash():
    """The git short hash of the current checkout, or None outside one."""
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=os.path.dirname(os.path.abspath(__file__)),
            capture_output=True,
            text=True,
            timeout=5,
            **NO_WINDOW,
        )
        if result.returncode == 0:
            return result.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def about_text():
    """Fuller version line for the About dialog, e.g.
    'Version 1.0.0 (build 8th July 2026, git a1b2c3d)' or, in dev,
    'Version 1.0.0 dev (git a1b2c3d)'."""
    build_date, git_hash = _build_info()
    if build_date:
        stamp = f"build {build_date}"
        if git_hash:
            stamp += f", git {git_hash}"
        return f"Version {__version__} ({stamp})"
    live = live_git_hash()
    if live:
        return f"Version {__version__} dev (git {live})"
    return f"Version {__version__} dev"
