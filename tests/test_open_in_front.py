"""A project the user chose to open comes to the front even when a key they
pressed while it loaded has ended the grant its opener gave it."""

import os
import sys
from types import SimpleNamespace

import pytest


pytest.importorskip("wx")

import main  # noqa: E402


@pytest.fixture
def opened(monkeypatch):
    """Opens the main window with everything it touches faked. Returns the
    steps taken, in order."""
    def open_window(asked_for, refused=False):
        steps = []
        frame = SimpleNamespace(refused=refused,
                                Show=lambda: steps.append("shown"))
        monkeypatch.setattr(main, "MainFrame", lambda **_kw: frame)
        monkeypatch.setattr(main.launcher, "claim_foreground",
                            lambda: steps.append("claimed"))
        monkeypatch.setattr(
            main.launcher, "accept_foreground",
            lambda _window, asked: steps.append(("accepted", asked)))
        monkeypatch.setattr(main, "_trace_front", lambda _when: None)
        monkeypatch.setattr(main.wx, "CallLater", lambda *_args: None)
        monkeypatch.setattr(main.sign_in, "start_background", lambda: None)
        main._open_main_window(False, asked_for=asked_for)
        return steps
    return open_window


def test_a_project_the_user_opened_claims_the_front_before_it_is_shown(opened):
    assert opened(True) == ["claimed", "shown", ("accepted", True)]


def test_any_other_window_only_asks(opened):
    assert opened(False) == ["shown", ("accepted", False)]


def test_a_window_the_user_would_not_open_is_never_shown(opened):
    assert opened(True, refused=True) == []


@pytest.fixture
def accept(monkeypatch):
    """Runs Windows' `accept_foreground` with process `front` in front.
    Returns what was done to the window, in order."""
    if sys.platform != "win32":
        pytest.skip("Windows' hand-over")
    from win import launcher

    def run(front, **asked):
        steps = []

        class Inline:
            def __init__(self, target, args, **_kwargs):
                self.start = lambda: target(*args)

        monkeypatch.setattr(launcher.threading, "Thread", Inline)
        monkeypatch.setattr(launcher, "log", lambda *_a, **_kw: None)
        monkeypatch.setattr(launcher.foreground, "front_window",
                            lambda: front)
        monkeypatch.setattr(launcher.foreground, "bring_forward",
                            lambda handle: steps.append(("forced", handle)))
        launcher.accept_foreground(
            SimpleNamespace(Raise=lambda: steps.append("raised"),
                            GetHandle=lambda: 7), **asked)
        return steps
    return run


@pytest.mark.parametrize("front", [(9, 4321, "Notepad"), None])
def test_refused_the_front_it_is_forced_forward(accept, front):
    assert accept(front, asked_for=True) == ["raised", ("forced", 7)]


def test_given_the_front_it_is_not_forced(accept):
    assert accept((7, os.getpid(), "DeadEyes"), asked_for=True) == ["raised"]


def test_a_window_nobody_asked_for_is_never_forced(accept):
    assert accept((9, 4321, "Notepad")) == ["raised"]


def test_no_letter_answers_the_folder_already_open_question(monkeypatch):
    """It can arrive while the user is typing, and a message box takes an
    access key without Alt."""
    from ui import main_frame

    labels = []
    question = SimpleNamespace(
        SetYesNoLabels=lambda *given: labels.extend(given),
        ShowModal=lambda: main_frame.wx.ID_NO, Destroy=lambda: None)
    monkeypatch.setattr(main_frame.launcher, "claim_foreground", lambda: None)
    monkeypatch.setattr(main_frame.wx, "MessageDialog",
                        lambda *_args: question)
    monkeypatch.setattr(main_frame, "log", lambda *_args, **_kw: None)
    assert not main_frame.MainFrame._ask_open_anyway(None, "C:\\x", "")
    assert labels == ["Open anyway", "Cancel"]
