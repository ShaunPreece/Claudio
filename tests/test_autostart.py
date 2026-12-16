"""Bringing the background Claudio back when a window opens and it is missing."""

import sys

import pytest

import autostart


@pytest.fixture
def installed(monkeypatch):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(autostart, "is_enabled", lambda: True)


def test_an_installed_window_restores_a_background_sign_in_starts(installed):
    assert autostart.restores_missing()


def test_nothing_starts_when_sign_in_does_not_start_it(installed, monkeypatch):
    monkeypatch.setattr(autostart, "is_enabled", lambda: False)
    assert not autostart.restores_missing()


def test_a_source_run_never_starts_one(installed, monkeypatch):
    monkeypatch.delattr(sys, "frozen")
    assert not autostart.restores_missing()


def test_a_window_starts_the_background_once_for_sign_in(
        installed, saved_settings, monkeypatch):
    import threading

    import background
    import settings

    started = threading.Event()
    saved_settings[settings.VOICE_INPUT] = False
    monkeypatch.setattr(background.peers, "reconfigure_background",
                        lambda: False)
    monkeypatch.setattr(autostart, "start_now", started.set)
    background.start_for_window()
    assert started.wait(2)
