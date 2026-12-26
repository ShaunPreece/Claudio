"""What the installer script must say, as compiling it cannot tell."""

import os

from helpers import PROJECT


SCRIPT = os.path.join(PROJECT, "..", "ProjectBuilds", "installer.iss")


def test_setup_does_not_pass_redirection_guard_on_to_claudio():
    """Inno Setup turns it on unless told not to, and the Claudio that Setup
    starts would inherit it, with every program under it."""
    with open(SCRIPT, encoding="utf-8-sig") as f:
        assert "RedirectionGuard=no" in f.read().splitlines()
