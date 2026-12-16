"""The Assistant and the Voice Assistant are one window.

A window IS a project in Claudio, and this one is on the assistant's folder in
Documents. The background process holding it outlives the phone, assistant
and voice input switches, which are not its only reason to exist.
"""

from types import SimpleNamespace

import pytest

import background
import peers
import settings
from helpers import FakeTray, peer_process


# ---- the assistant's folder ----------------------------------------------

def test_the_assistant_folder_starts_with_standing_instructions(
        tmp_path, saved_settings):
    folder = tmp_path / "Claudio Assistant"
    saved_settings[settings.ASSISTANT_FOLDER] = str(folder)
    background.assistant_folder()
    assert (folder / "CLAUDE.md").exists()


# ---- the window outliving the switches -------------------------------------

wx = pytest.importorskip("wx")

import ui.background_host as host_module  # noqa: E402


def _assistant(shown=True):
    """Enough of the assistant's window for the lifecycle, without building it."""
    return SimpleNamespace(IsShown=lambda: shown, voice=SimpleNamespace(speaker=1),
                           close_for_good=lambda: None)


def test_both_switches_off_and_no_window_ends_the_process(host):
    host.apply()
    assert host.exits == [True]


def test_the_window_on_screen_keeps_the_process_with_both_switches_off(host):
    host.assistant = _assistant()
    host.apply()
    assert host.exits == []


def test_the_window_hidden_does_not_keep_the_process(host):
    # Closed with no switch on, nothing is left to run for.
    host.assistant = _assistant(shown=False)
    host.apply()
    assert host.exits == [True]


def test_the_assistant_alone_has_the_icon(host):
    host.assistant = _assistant()
    host.apply()
    assert isinstance(host.tray, FakeTray)


def test_the_icon_stays_while_the_process_runs(host, monkeypatch, saved_settings):
    saved_settings[settings.ASSISTANT] = True
    monkeypatch.setattr(host.listener, "apply", lambda **kwargs: None)
    host.assistant = _assistant()
    host.apply()
    tray = host.tray
    assert isinstance(tray, FakeTray)
    saved_settings[settings.ASSISTANT] = False
    host.apply()
    assert host.tray is tray
    assert host.exits == []


def test_voice_going_off_leaves_the_window_but_takes_its_voice(host):
    assistant = _assistant()
    host.assistant = assistant
    host.listener.stop()
    host._follow_listener(False)
    assert host.assistant is assistant
    assert assistant.voice.speaker is None


def test_the_assistant_off_takes_its_voice_while_voice_input_keeps_one(host):
    # Voice input keeps the listener's speaker for its own lines; that speaker
    # must not stay with the Assistant, or it answers and asks aloud.
    assistant = _assistant()
    host.assistant = assistant
    host.listener.speaker = object()
    host._follow_listener(False)
    assert host.assistant is assistant
    assert assistant.voice.speaker is None


def test_the_assistant_on_gives_its_window_the_voice(host):
    assistant = _assistant()
    host.assistant = assistant
    speaker = object()
    host.listener.speaker = speaker
    host._follow_listener(True)
    assert assistant.voice.speaker is speaker


def test_voice_going_off_closes_the_window_nobody_is_looking_at(host):
    host.assistant = _assistant(shown=False)
    host.listener.stop()
    host._follow_listener(False)
    assert host.assistant is None


def test_a_switch_that_is_on_keeps_the_process_when_the_window_closes(
        host, saved_settings):
    saved_settings[settings.PROJECT_LAUNCHER] = True
    assert host.still_wanted()


# ---- voice input, which runs for the windows rather than from sign-in ----

def test_voice_input_runs_only_while_a_window_is_open(host, monkeypatch, saved_settings):
    saved_settings[settings.VOICE_INPUT] = True
    monkeypatch.setattr(peers, "find", lambda: [4242])
    assert host.serving_voice_input()
    assert host.still_wanted()
    monkeypatch.setattr(peers, "find", lambda: [])
    assert not host.serving_voice_input()
    assert not host.still_wanted()


def test_the_last_window_closing_ends_the_process(host, monkeypatch, saved_settings):
    listened = []
    monkeypatch.setattr(host.listener, "apply",
                        lambda **kwargs: listened.append(kwargs))
    saved_settings[settings.VOICE_INPUT] = True
    monkeypatch.setattr(peers, "find", lambda: [4242])
    host.apply()
    assert listened == [{"wanted": True, "assistant": False}]
    assert host.exits == []
    monkeypatch.setattr(peers, "find", lambda: [])
    host.apply()
    assert host.exits == [True]


def test_voice_input_alone_has_the_icon(host, monkeypatch, saved_settings):
    """Its hidden frame is the process's only top-level window, without which
    wxPython's MainLoop returns at once."""
    monkeypatch.setattr(host.listener, "apply", lambda **kwargs: None)
    saved_settings[settings.VOICE_INPUT] = True
    monkeypatch.setattr(peers, "find", lambda: [4242])
    host.apply()
    assert isinstance(host.tray, FakeTray)
    assert host.tray.tooltip == ("Claudio in the background: voice input for "
                                 "your open Claudio windows")
    assert [label for label, _ in host.tray_windows()] == [
        "&Open the Assistant"]
    assert host.exits == []


def test_nothing_else_running_means_the_window_was_the_process(host):
    assert not host.still_wanted()


def test_the_background_claims_the_window_at_once(host):
    # Answered on the peers thread before the window is built: a caller left
    # waiting for the build can start a background of its own.
    shown = []
    host.show_assistant = lambda: shown.append(True)
    assert host._asked_for_assistant() is True
    assert shown == []
    wx.GetApp().Yield(True)
    assert shown == [True]


# ---- asking the background for it ------------------------------------------

from ui import projects_menu as menus  # noqa: E402


def test_the_assistant_in_the_background_asks_its_own_host():
    asked = []
    frame = SimpleNamespace(background=SimpleNamespace(
        show_assistant=lambda: asked.append(True)))
    menus.ProjectsMenu(frame).open_assistant()
    assert asked == [True]


def test_the_assistant_elsewhere_asks_over_the_pipe(monkeypatch):
    started = []
    monkeypatch.setattr(menus.peers, "show_assistant", lambda: True)
    monkeypatch.setattr(menus.autostart, "start_now",
                        lambda **kw: started.append(kw))
    menus.ProjectsMenu(SimpleNamespace(background=None))._ask_for_assistant()
    assert started == []


def test_the_assistant_starts_a_background_when_none_answers_and_says_so(monkeypatch):
    started, said = [], []
    monkeypatch.setattr(menus.peers, "show_assistant", lambda: False)
    monkeypatch.setattr(menus.autostart, "start_now",
                        lambda **kw: started.append(kw))
    monkeypatch.setattr(menus.wx, "CallAfter", lambda fn, *args: fn(*args))
    frame = SimpleNamespace(background=None,
                            transcript=SimpleNamespace(announce=said.append))
    menus.ProjectsMenu(frame)._ask_for_assistant()
    assert started == [{"show_assistant": True}]
    assert said == ["Opening the Assistant."]


# ---- the pipe --------------------------------------------------------------

# A background Claudio: answers for its assistant window and reports the ask.
PEER = r"""
import sys
sys.path.insert(0, sys.argv[1])
import peers

def show():
    print("asked", flush=True)
    return True

peers.on_show_assistant(show)
peers.serve(type("H", (), {"peer_status": lambda self: {}})())
print(__import__("os").getpid(), flush=True)
sys.stdin.read()
"""


@pytest.fixture
def listening_background(monkeypatch):
    with peer_process(PEER) as proc:
        # Only this one. The real background Claudio is usually running while
        # the suite is, and asking it would put its window in front of
        # whatever the user is doing.
        monkeypatch.setattr(peers, "find", lambda: [proc.peer_pid])
        monkeypatch.setattr(peers, "grant_foreground", lambda _pid: None)
        yield proc


def test_a_running_background_is_asked_for_its_window(listening_background):
    assert peers.show_assistant() is True
    assert listening_background.stdout.readline().strip() == "asked"


def test_no_background_running_is_said_so(monkeypatch):
    monkeypatch.setattr(peers, "find", lambda: [])
    assert peers.show_assistant() is False


# ---- the icon saying what it runs for ----------------------------------------

def test_the_tooltip_names_every_reason_and_fits_windows(
        host, monkeypatch, saved_settings):
    saved_settings[settings.PROJECT_LAUNCHER] = True
    saved_settings[settings.ASSISTANT] = True
    saved_settings[settings.VOICE_INPUT] = True
    monkeypatch.setattr(peers, "find", lambda: [4242])
    said = host.tooltip()
    assert said == ("Claudio in the background: the Project Launcher, the "
                    "Voice Assistant and voice input for your open Claudio "
                    "windows")
    # NOTIFYICONDATA's szTip holds 128 characters with the terminator.
    assert len(said) <= 127


def test_the_assistants_window_alone_is_named_as_the_reason(host):
    host.assistant = _assistant()
    assert host.tooltip() == ("Claudio in the background: the Assistant's "
                              "window")


def test_the_tooltip_follows_the_windows(host, monkeypatch, saved_settings):
    monkeypatch.setattr(host.listener, "apply", lambda **kwargs: None)
    saved_settings[settings.VOICE_INPUT] = True
    saved_settings[settings.PROJECT_LAUNCHER] = True
    monkeypatch.setattr(host_module, "MainFrame",
                        lambda **kwargs: SimpleNamespace(IsShown=lambda: False))
    monkeypatch.setattr(peers, "find", lambda: [4242])
    host.apply()
    assert "voice input" in host.tray.tooltip
    monkeypatch.setattr(peers, "find", lambda: [])
    host.apply()
    assert host.tray.tooltip == ("Claudio in the background: the Project "
                                 "Launcher")


def test_the_background_is_listed_only_while_a_window_shows(
        host, monkeypatch, saved_settings):
    # Listed with nothing on screen, a Mac's Command+Tab offers an app with
    # nothing in it.
    monkeypatch.setattr(host.listener, "apply", lambda **kwargs: None)
    saved_settings[settings.PROJECT_LAUNCHER] = True
    shown = {"now": False}
    monkeypatch.setattr(host_module, "MainFrame", lambda **kwargs:
                        SimpleNamespace(IsShown=lambda: shown["now"]))
    listed = []
    monkeypatch.setattr(host_module.foreground, "set_listed", listed.append)
    host.apply()
    shown["now"] = True
    host.apply()
    assert listed == [False, True]


def test_reopen_with_no_window_on_screen_opens_a_conversation(
        host, monkeypatch):
    # A Mac's Dock reopens the running background rather than starting a
    # copy, so without this a Dock click finds an app with no windows.
    host.assistant = _assistant(shown=False)
    opened = []
    monkeypatch.setattr(host_module, "launch_new_instance", opened.append)
    monkeypatch.setattr(host_module.project_tools, "projects_root",
                        lambda: "/projects")
    host.reopen()
    assert opened == ["/projects"]


def test_reopen_brings_the_window_on_screen_forward(host, monkeypatch):
    shown = []
    host.assistant = _assistant()
    host.assistant.show_from_tray = lambda: shown.append(True)
    monkeypatch.setattr(host_module, "launch_new_instance",
                        lambda folder: pytest.fail("opened a window"))
    host.reopen()
    assert shown == [True]


def test_closing_the_assistant_with_the_voice_off_closes_it_for_good(
        host, monkeypatch, saved_settings):
    # Hidden, it would stay on the tray menu and keep a claude.exe running
    # for a window nobody can reach except from there.
    monkeypatch.setattr(host.listener, "apply", lambda **kwargs: None)
    saved_settings[settings.VOICE_INPUT] = True
    monkeypatch.setattr(peers, "find", lambda: [4242])
    closed = []
    host.assistant = SimpleNamespace(
        IsShown=lambda: False, voice=SimpleNamespace(speaker=1),
        close_for_good=lambda: closed.append(True))
    host.window_hidden()
    assert closed == [True]
    assert host.assistant is None
    assert host.exits == []


def test_the_last_background_window_closing_ends_the_process(host):
    host.assistant = _assistant(shown=False)
    host.window_hidden()
    assert host.exits == [True]


# ---- a background window closing for good ------------------------------------

import threading  # noqa: E402

from ui.listen_lock import ListenLock  # noqa: E402
from ui.main_frame import MainFrame  # noqa: E402


def _closing_frame(drive):
    """Enough of a background MainFrame for `_on_close` to close it for good."""
    stub = SimpleNamespace(close=lambda: None, IsRunning=lambda: False,
                           shutdown=lambda: None, peer_turn_on=None)
    return SimpleNamespace(
        background=object(), _exiting=True, IsShown=lambda: False,
        updates=stub, _prompt_taker=None, remote=stub, listen_lock=stub,
        _drive=drive, _activity_timer=stub, history=stub, app_updates=stub,
        engine=None, _stream_log=stub, _focus_log=stub,
        _swap_claim=lambda claim: None, Destroy=lambda: None)


def test_closing_a_window_for_good_ends_its_drive():
    # The engine goes with the window, so no turn end would reach the drive,
    # which would go on watching the keyboard and ticking in a background
    # that carries on.
    finished = []
    frame = _closing_frame(SimpleNamespace(finish=lambda: finished.append(True)))
    MainFrame._on_close(frame, SimpleNamespace(CanVeto=lambda: True))
    assert finished == [True]


def test_a_window_with_no_drive_closes_without_one():
    MainFrame._on_close(_closing_frame(None), SimpleNamespace(CanVeto=lambda: True))


def test_being_in_front_is_read_from_any_thread():
    # Asked from the engine's thread, where IsActive cannot answer.
    frame = SimpleNamespace(in_front=True,
                            transcript=SimpleNamespace(reading_away=True))
    lock = ListenLock(frame, hwnd=1)
    answers = []

    def ask():
        answers.append(lock.spoken_to_away())
        frame.in_front = False
        answers.append(lock.spoken_to_away())

    thread = threading.Thread(target=ask)
    thread.start()
    thread.join()
    assert answers == [False, True]
