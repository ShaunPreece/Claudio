"""Bringing the background Claudio back when a window opens and it is missing,
and its sign-in entry when the switches call for one and it is gone."""

import sys
import threading

import pytest

import autostart
import background
import settings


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
    started = threading.Event()
    saved_settings[settings.VOICE_INPUT] = False
    monkeypatch.setattr(background.peers, "reconfigure_background",
                        lambda: False)
    monkeypatch.setattr(autostart, "start_now", started.set)
    background.start_for_window()
    assert started.wait(2)


@pytest.fixture
def entry(installed, saved_settings, monkeypatch):
    """The commands written as the sign-in entry, with none there to begin
    with and both sign-in switches off."""
    written = []
    saved_settings[settings.PROJECT_LAUNCHER] = False
    saved_settings[settings.ASSISTANT] = False
    monkeypatch.setattr(autostart, "is_enabled", lambda: False)
    monkeypatch.setattr(autostart, "write_entry", written.append)
    return written


@pytest.mark.parametrize("switch", [settings.PROJECT_LAUNCHER,
                                    settings.ASSISTANT])
def test_a_reinstall_that_kept_the_settings_gets_its_entry_back(
        entry, saved_settings, switch):
    saved_settings[switch] = True
    background.keep_sign_in_entry()
    assert entry == [autostart.launch_command()]


def test_no_entry_is_written_with_both_switches_off(entry):
    background.keep_sign_in_entry()
    assert entry == []


def test_an_entry_for_another_copy_is_pointed_at_this_one(entry, monkeypatch):
    monkeypatch.setattr(autostart, "is_enabled", lambda: True)
    background.keep_sign_in_entry()
    assert entry == [autostart.launch_command()]


def test_a_source_run_leaves_the_entry_alone(entry, saved_settings,
                                             monkeypatch):
    saved_settings[settings.PROJECT_LAUNCHER] = True
    monkeypatch.delattr(sys, "frozen")
    background.keep_sign_in_entry()
    assert entry == []
