"""`auth_status` reads the account even with a terminal escape after the JSON,
which Claude Code 2.1.292 writes even on a pipe."""

import sys
import types

import pytest

import updater


_JSON = '{\n  "loggedIn": true,\n  "email": "someone@example.com"\n}'


@pytest.mark.parametrize("tail", ["", "\n", "\x1b[2G\n"])
def test_the_account_is_read(monkeypatch, tail):
    monkeypatch.setattr(updater, "_run", lambda *a, **k: types.SimpleNamespace(
        stdout=_JSON + tail, stderr=""))
    assert updater.auth_status() == {"loggedIn": True,
                                     "email": "someone@example.com"}


def test_output_with_no_object_is_an_error(monkeypatch):
    monkeypatch.setattr(updater, "_run", lambda *a, **k: types.SimpleNamespace(
        stdout="something went wrong", stderr=""))
    assert "error" in updater.auth_status()


def test_the_cli_output_is_read_as_utf8():
    # The Cyrillic ya is D1 8F in UTF-8, and cp1252 has no character for 8F.
    printer = ("import sys; "
               "sys.stdout.buffer.write('Soci\u00e9t\u00e9 \u044f'.encode('utf-8'))")
    result = updater._run([sys.executable, "-c", printer], timeout=30)
    assert result.stdout == "Soci\u00e9t\u00e9 \u044f"


def test_a_timeout_ends_the_programs_a_command_started_too():
    """A grandchild holding the pipes, as a program started through cmd.exe
    does, must not turn the time limit into a hang."""
    import subprocess
    import time

    import pytest

    parent = ("import subprocess, sys, time; "
              "subprocess.Popen([sys.executable, '-c', "
              "'import time; time.sleep(20)']); time.sleep(20)")
    began = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        updater._run([sys.executable, "-c", parent], timeout=1)
    assert time.monotonic() - began < 10
