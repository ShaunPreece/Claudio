"""Shared setup: the app's sources on the import path, and every test kept
off the user's sound, settings, logs, windows and keyboard."""

import asyncio
import os
import sys
import threading

import pytest


sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "Project"))

import sounds


# Self Drive's own tests, written against Windows' half (the Mac half's are
# test_mac_selfdrive_*), and tests of what only Windows has: its desktop and window tests, the hidden
# desktop runner, and the voice's screen reader tests, written with NVDA and
# JAWS.
collect_ignore_glob = [] if sys.platform == "win32" else [
    "test_selfdrive_*.py", "desktop", "test_run_hidden.py",
    "test_voice_screen_reader.py"]


def _background_only():
    """On a Mac, make the suite a process with no Dock icon and no menu bar.
    The venv's Python is Homebrew's Python.app, so the first wx window would
    otherwise register an app called Python, and VoiceOver says it launched
    while the user is working elsewhere. wx sets its own policy as its app
    starts, so this is set again after (`app`)."""
    from AppKit import NSApplication, NSApplicationActivationPolicyProhibited

    NSApplication.sharedApplication().setActivationPolicy_(
        NSApplicationActivationPolicyProhibited)


def _desktop_tests_chosen(config):
    """Whether this run includes the desktop tests, which take the keyboard
    and need an app that can come forward. The suite's own options add
    "not desktop" to every run, which is the opposite."""
    chosen = (config.option.markexpr or "").replace("not desktop", "")
    return "desktop" in chosen


def pytest_configure(config):
    if sys.platform == "darwin" and not _desktop_tests_chosen(config):
        _background_only()


@pytest.fixture(autouse=True, scope="session")
def own_logs(tmp_path_factory):
    """Logs go to a folder of the suite's own. The real logs are what a drive
    is debugged from, and test runs interleaved with a real drive's lines
    read as that drive doing things it never did."""
    import paths

    folder = str(tmp_path_factory.mktemp("logs"))
    real = paths.logs_dir
    paths.logs_dir = lambda: folder
    yield
    paths.logs_dir = real


class SavedSettings(dict):
    """settings.json as a dict, keyed by key, that also takes a
    `settings.Setting` wherever it takes a key. `writes` holds each save, so
    a test can tell how many writes a change took."""

    def __init__(self):
        super().__init__()
        self.writes = []

    @staticmethod
    def _key(key):
        return getattr(key, "key", key)

    def __getitem__(self, key):
        return super().__getitem__(self._key(key))

    def __setitem__(self, key, value):
        super().__setitem__(self._key(key), value)

    def __contains__(self, key):
        return super().__contains__(self._key(key))

    def get(self, key, default=None):
        return super().get(self._key(key), default)

    def save(self, changes):
        self.writes.append(dict(changes))
        dict.update(self, changes)


@pytest.fixture(autouse=True)
def saved_settings(monkeypatch):
    """Every test reads and saves settings in memory, never the user's real
    settings.json. Fill it to set a setting; read it to see what was saved."""
    import paths

    store = SavedSettings()
    monkeypatch.setattr(paths, "read_settings", lambda: dict(store))
    monkeypatch.setattr(paths, "save_settings", store.save)
    return store


@pytest.fixture(autouse=True)
def no_system_settings(monkeypatch):
    """The system's settings app reads as closed and is never closed for
    real: setup closes it when its steps opened it."""
    import permissions

    monkeypatch.setattr(permissions, "settings_open", lambda: False)
    monkeypatch.setattr(permissions, "close_settings", lambda: None)


@pytest.fixture(autouse=True)
def no_sound_devices(monkeypatch):
    """The system's default sound devices read as unknown, so no test
    refreshes PortAudio under a stream of its own because a headset was
    connected while the suite ran (`voice.audio_streams`)."""
    import sound_devices

    monkeypatch.setattr(sound_devices, "defaults", lambda: None)
    monkeypatch.setattr(sound_devices, "input_is_bluetooth", lambda: None)
    monkeypatch.setattr(sound_devices, "input_is_wired_headset", lambda: None)


@pytest.fixture(autouse=True)
def no_reader_audio_offer(monkeypatch):
    """The screen reader reads as off for the System Audio Recording offer,
    so a test window coming to the front with VoiceOver running opens no
    dialog over the suite (`MainFrame.offer_reader_audio`)."""
    import reader_audio_permission

    monkeypatch.setattr(reader_audio_permission, "reader_on", lambda: False)


@pytest.fixture(autouse=True)
def no_permission_steps(monkeypatch):
    """No permission to explain or ask for, so a test that saves App settings
    with a double tap, or reaches setup's permissions step, opens no dialog
    that waits for a key, and reads nothing of the real Mac's. A test of the
    steps supplies its own."""
    import permissions

    monkeypatch.setattr(permissions, "steps", lambda *args, **kwargs: [])
    monkeypatch.setattr(permissions, "every_step", lambda *args: [])


@pytest.fixture(autouse=True, scope="session")
def silent():
    # Cues are real even when the speech channel is a fake, so a test that
    # builds a Narrator plays tones at somebody who is listening to the app.
    sounds.set_enabled(False)
    # So is the screen reader silencer: every Narrator and voice a test builds
    # cancels the user's screen reader each time it speaks, cutting off
    # whatever they are listening to for the length of the suite.
    from voice import channels

    real_voice = channels.silencer
    channels.silencer = lambda excluding=None: None
    if sys.platform != "win32":
        yield
        channels.silencer = real_voice
        return
    from win.selfdrive import speech

    real = speech.silencer
    speech.silencer = lambda excluding=None: None
    yield
    speech.silencer = real
    channels.silencer = real_voice


@pytest.fixture(scope="session")
def app(request):
    """The one wx.App for the whole run. A second App replaces the first as
    wx's global app, and when either is collected wx clears that global, so
    a later test finds no app ("The wx.App object must be created first")
    at a moment that depends on garbage collection."""
    wx = pytest.importorskip("wx")
    import saved_windows

    saved_windows.ignore()
    made = wx.GetApp() or wx.App(False)
    if sys.platform == "darwin" and not _desktop_tests_chosen(request.config):
        _background_only()
    return made


@pytest.fixture
def running_engine():
    """An engine on a live loop with no CLI behind it: each test sets
    `_control`, or `client` for a client method. Nothing goes out through
    on_event."""
    from engine import Engine

    events = []
    eng = Engine(events.append, permission_handler=None)
    eng.loop = asyncio.new_event_loop()
    eng.client = object()
    # Shutdown registers the engine's thread for `wait_for_shutdowns`.
    thread = eng._thread = threading.Thread(target=eng.loop.run_forever,
                                            daemon=True)
    thread.start()
    yield eng
    eng.loop.call_soon_threadsafe(eng.loop.stop)
    thread.join(5)
    eng.loop.close()
    assert events == []


@pytest.fixture
def host_switches():
    """The settings `host` is built with, over every background switch off.
    A test file overrides this fixture to build its host differently."""
    return {}


@pytest.fixture
def host(app, monkeypatch, saved_settings, host_switches):
    """The background Claudio, with a FakeTray for its icon, no other Claudio
    window on the machine, and `exit` recorded in `exits` instead of run."""
    import wx

    import peers
    import settings
    import ui.background_host as host_module
    from helpers import FakeTray

    monkeypatch.setattr(peers, "on_reconfigure", lambda callback: None)
    monkeypatch.setattr(peers, "on_show_assistant", lambda callback: None)
    monkeypatch.setattr(peers, "find", lambda: [])
    monkeypatch.setattr(host_module, "TrayIcon", FakeTray)
    for switch in (settings.PROJECT_LAUNCHER, settings.ASSISTANT,
                   settings.VOICE_INPUT):
        saved_settings[switch] = False
    for switch, value in host_switches.items():
        saved_settings[switch] = value
    built = host_module.BackgroundHost()
    built.exits = []
    built.exit = lambda: built.exits.append(True)
    yield built
    app.Unbind(wx.EVT_QUERY_END_SESSION)
    app.Unbind(wx.EVT_END_SESSION)


@pytest.fixture
def lock_folder(tmp_path, monkeypatch):
    """Window and background locks taken in a folder of the test's own, so a
    test neither meets nor holds the running Claudio's."""
    import locks

    folder = tmp_path / "locks"
    folder.mkdir()
    monkeypatch.setattr(locks, "lock_dir", lambda: str(folder))


@pytest.fixture
def no_focus(monkeypatch):
    """For tests that build real dialogs hidden. A control given focus in a
    hidden dialog still activates it, and the screen reader announces a
    dialog that nobody can see."""
    import wx

    monkeypatch.setattr(wx.Window, "SetFocus", lambda self: None)


@pytest.fixture
def build_settings(app, no_focus, monkeypatch):
    """Build App settings hidden, with `voices` as the installed Windows
    voices, every screen reader switch on, and any keyword argument over the
    defaults. Each dialog is destroyed at teardown."""
    import wx

    from helpers import settings_arguments
    from ui import settings_dialog

    built = []

    def make(voices=(), **extra):
        monkeypatch.setattr(settings_dialog.system_voices, "names",
                            lambda: list(voices))
        built.append(settings_dialog.SettingsDialog(
            None, **settings_arguments() | extra))
        return built[-1]

    yield make
    for dialog in built:
        dialog.Destroy()
    # A top-level window is deleted at the next idle time, which never comes
    # with no event loop running; left pending, wx complains at exit that its
    # window class still has windows.
    wx.GetApp().Yield(True)


@pytest.fixture
def live_windows(monkeypatch):
    """Every window handle is taken to be open: Windows says the made-up
    handles the Self Drive tests use are gone."""
    from win.selfdrive import native

    monkeypatch.setattr(native.win32gui, "IsWindow", lambda _hwnd: True)


@pytest.fixture(autouse=True)
def no_peer_listener(request):
    """No silent test may leave this process listening as a Claudio window:
    the user's own Claudio finds every listener through `peers.find`, and would
    count pytest as a window, keep a background running for it, and ask it for
    status. A test of the pipe itself serves from a `peer_process`."""
    yield
    if request.node.get_closest_marker("desktop"):
        return
    import peers

    assert not peers._listening, (
        "This test started the peer listener. Fake peers._start_listening.")


@pytest.fixture(autouse=True)
def no_real_input(request, monkeypatch):
    """No silent test may send keystrokes, move the pointer, raise a window or
    move focus. The user is working in another window while the suite runs, and
    all of those land there: a background thread that mistakes the user's
    window for a sign-in browser taps Alt into it and moves its focus.
    Refused here rather than trusted to each test, because the offender can be
    a thread the test never knew it started. Desktop tests, which exist to do
    exactly this, are left alone."""
    if request.node.get_closest_marker("desktop"):
        return

    def refuse(*_args, **_kwargs):
        raise AssertionError(
            "A silent test tried to send input or move focus. Fake the call, "
            "or mark the test desktop.")

    if sys.platform != "win32":
        import foreground

        for name in ("bring_forward", "raise_window", "bring_own_forward",
                     "activate"):
            monkeypatch.setattr(foreground, name, refuse)
        # Listing the process makes it an ordinary app again, and VoiceOver
        # announces Python launching (`_background_only`).
        monkeypatch.setattr(foreground, "set_listed", lambda listed: None)
        if sys.platform == "darwin":
            from mac.selfdrive import keyboard

            monkeypatch.setattr(keyboard, "_post", refuse)
        return
    from win.selfdrive import native, uia

    monkeypatch.setattr(native, "_send", refuse)
    monkeypatch.setattr(native, "_force_foreground", refuse)
    monkeypatch.setattr(uia._Element, "set_focus", refuse)
