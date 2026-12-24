"""Signing in without a terminal, against a stand-in for `claude auth login`.

The stand-in behaves as the real CLI does on pipes: it prints the fallback
address on a line of its own, then a code prompt with NO newline, and waits.
CLAUDE_CONFIG_DIR points at a temporary folder throughout, and the saved login
is read from a file there on every system, so the real login is never read or
written.
"""

import sys
import textwrap
import threading

import pytest

import login
import updater
from helpers import settle


URL = "https://claude.com/cai/oauth/authorize?code=true&state=abc"

_FAKE = textwrap.dedent(f"""
    import os, sys, time
    mode = sys.argv[1]
    if mode == "silent":
        time.sleep(30)
    print("Opening browser to sign in")
    print("If the browser didn't open, visit: {URL}")
    sys.stdout.write("Paste code here if prompted > ")
    sys.stdout.flush()
    if mode == "code":
        # A wrong code is answered on the prompt's line, and another awaited.
        while sys.stdin.readline().strip() != "right-code":
            print("Invalid code. Please make sure the full code was copied.",
                  flush=True)
        print("Login successful.")
        sys.exit(0)
    if mode == "credentials":
        time.sleep(0.5)
        with open(os.path.join(os.environ["CLAUDE_CONFIG_DIR"],
                               ".credentials.json"), "w") as f:
            f.write("new login")
        time.sleep(30)
    if mode == "wait":
        time.sleep(30)
""")


@pytest.fixture
def run(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    # Kept out of the real signin.log, where it would read as a real attempt.
    monkeypatch.setattr(login, "log", lambda _line: None)
    credentials = tmp_path / ".credentials.json"
    credentials.write_text("old login")
    monkeypatch.setattr(updater, "stored_login_signature",
                        lambda: credentials.read_text())
    script = tmp_path / "fake_claude.py"
    script.write_text(_FAKE)
    started = []

    def start(mode):
        changed = threading.Event()
        attempt = login.Login(on_change=changed.set,
                              command=[sys.executable, str(script), mode])
        attempt.start()
        started.append(attempt)
        return attempt

    yield start
    for attempt in started:
        attempt.cancel()


def test_the_address_is_read_while_the_prompt_waits(run):
    attempt = run("wait")
    assert settle(lambda: attempt.url == URL, 5.0)
    assert not attempt.finished


def test_a_pasted_code_reaches_the_process(run):
    attempt = run("code")
    assert settle(lambda: attempt.url, 5.0)
    assert attempt.submit_code("right-code")
    assert settle(lambda: attempt.finished, 5.0)
    assert attempt.succeeded is True


def test_a_rejected_code_is_answered_and_another_awaited(run):
    attempt = run("code")
    assert settle(lambda: attempt.url, 5.0)
    attempt.submit_code("wrong-code")
    assert settle(lambda: attempt.replies == 1, 5.0)
    # The prompt shares the reply's line and is not part of it.
    assert attempt.reply == ("Invalid code. Please make sure the full code "
                             "was copied.")
    assert not attempt.finished
    attempt.submit_code("wrong-again")
    assert settle(lambda: attempt.replies == 2, 5.0)
    assert attempt.submit_code("right-code")
    assert settle(lambda: attempt.finished, 5.0)
    assert attempt.succeeded is True


def test_new_credentials_finish_a_process_left_waiting(run, monkeypatch):
    monkeypatch.setattr(login, "_EXIT_GRACE", 0.3)
    attempt = run("credentials")
    assert settle(lambda: attempt.finished, 5.0)
    assert attempt.succeeded is True


def test_a_process_that_says_nothing_did_not_start(run, monkeypatch):
    monkeypatch.setattr(login, "START_TIMEOUT", 0.5)
    attempt = run("silent")
    assert settle(lambda: attempt.finished, 5.0)
    assert attempt.started is False
    assert attempt.succeeded is False


def test_cancelling_is_never_a_success(run):
    attempt = run("wait")
    assert settle(lambda: attempt.url, 5.0)
    attempt.cancel()
    assert settle(lambda: attempt.finished, 5.0)
    assert attempt.succeeded is False
    assert attempt.cancelled


def test_a_cancel_while_starting_leaves_no_process(tmp_path, monkeypatch):
    """start() runs off the UI thread, so Cancel can come first."""
    monkeypatch.setattr(login, "log", lambda _line: None)
    monkeypatch.setattr(updater, "stored_login_signature", lambda: None)
    script = tmp_path / "fake_claude.py"
    script.write_text(_FAKE)
    attempt = login.Login(on_change=lambda: None,
                          command=[sys.executable, str(script), "wait"])
    attempt.cancel()
    attempt.start()
    assert settle(lambda: attempt._process.poll() is not None, 5.0)
