"""What Claudio hands to the installer that updates it, so the window that
asked comes back. DevTools/setup_reopen_check.py runs the installer's side."""

import os
import re
import sys

import pytest

from helpers import PROJECT


if sys.platform != "win32":
    pytest.skip("the Windows installer", allow_module_level=True)

from win import installer  # noqa: E402


@pytest.fixture
def started(monkeypatch):
    commands = []
    monkeypatch.setattr(installer.subprocess, "Popen",
                        lambda command, **_options: commands.append(command))
    return commands


def test_setup_is_told_what_to_open_claudio_with_again(started):
    installer.start(r"C:\u\Claudio-Setup-9.0.0.exe",
                    ["--folder", r"C:\My projects\One", "--resume", "0b1c"],
                    r"C:\logs\update.log")
    [command] = started
    assert [argument.partition("=")[2] for argument in command
            if argument.startswith("/REOPENARG=")] == [
        "--folder", r"C:\My projects\One", "--resume", "0b1c"]
    # Setup opens Claudio again only when it is given this.
    assert "/RESTARTAPPLICATIONS" in command


def test_the_installer_reads_the_switch_claudio_sends(started):
    installer.start(r"C:\u\Claudio-Setup-9.0.0.exe", ["--tray"], r"C:\l.log")
    with open(os.path.join(PROJECT, "..", "ProjectBuilds", "installer.iss"),
              encoding="utf-8-sig") as f:
        length, switch = re.search(
            r"CompareText\(Copy\(ParamStr\(I\), 1, (\d+)\), '(/\w+=)'\)",
            f.read()).groups()
    assert int(length) == len(switch)
    assert f"{switch}--tray" in started[0]
