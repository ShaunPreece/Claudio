"""The Mac's scripts are executable in git. Windows keeps no such bit, so a
script added or re-added there arrives on the Mac as one that Finder and
`./name` refuse to run. `git update-index --chmod=+x <file>` sets it."""

import os
import subprocess

import pytest

from helpers import PROJECT


def test_every_mac_script_is_executable():
    try:
        listed = subprocess.run(
            ["git", "ls-files", "-s", "*.sh", "*.command"],
            cwd=os.path.dirname(PROJECT), capture_output=True, text=True,
            encoding="utf-8", check=True).stdout.splitlines()
    except (OSError, subprocess.CalledProcessError):
        # Such as the copy `DevTools/mac_sync.sh` makes, which has no .git.
        pytest.skip("not a git checkout")
    assert listed
    refused = [line for line in listed if not line.startswith("100755 ")]
    assert not refused, refused
