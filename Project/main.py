"""Entry point for Claudio.

Creates the wx application and opens the main window, which starts its Claude
engine, or first-run setup (`ui.welcome_window`) while Claude Code is missing
or a setup step is owed. The working folder defaults to the directory the
launcher passes in (or the current directory). Another folder opens from the
Projects menu, in a window of its own.
"""

import time

# Before the app's imports, which are most of a window's start-up
# (`startup_trace`).
_PROCESS_BEGAN = time.time()

import multiprocessing
import os
import sys
import threading


if __name__ == "__main__":
    # BEFORE THE APP IS IMPORTED. multiprocessing starts its helpers, such as
    # the resource tracker, by running sys.executable with "-c", and in a
    # PyInstaller build that executable is Claudio: without this each helper
    # starts a whole Claudio, with a window and a background Claudio of its
    # own. PyInstaller's version runs the helper and exits; from source it
    # does nothing.
    multiprocessing.freeze_support()

import wx


# Allow "from engine import Engine" and "from ui.* import *" whether run as a
# script or a module.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import autostart
import background
import crash_log
import display_scaling
import engine
import foreground
import launcher
import paths
import peers
import saved_windows
import settings
import sounds
import startup_trace
import updater
from child_processes import hide_child_consoles, stop_bundle_leaking_to_children
from locks import claim_background
from selfupdate import restart
from system_names import SWITCH_KEYS
from ui import dark_mode, focus_resync, sign_in, window_chrome
from ui.background_host import BackgroundHost
from ui.main_frame import MainFrame
from ui.welcome_window import WelcomeWindow
from voice import voice_log


class ClaudioApp(wx.App):
    """`on_reopen`, when set, answers macOS's reopen event in place of wx's
    default, which only restores a window and so does nothing in a process
    with none on screen. Windows never sends it."""

    on_reopen = None

    def MacReopenApp(self):
        if self.on_reopen is None:
            super().MacReopenApp()
        else:
            self.on_reopen()


def _log_launch():
    """What started this process, in launch.log. Each window and the
    background Claudio is a process of its own, and one starting when
    nothing in Claudio asked for it is otherwise untraceable. On a Mac,
    XPC_SERVICE_NAME is the launchd job a process runs under: the login
    item's label, or "application.<bundle id>..." for one LaunchServices
    started."""
    from applog import log

    parent = os.getppid()
    log(f"{os.getpid()} started by {parent} with {sys.argv[1:]}, job "
        f"{os.environ.get('XPC_SERVICE_NAME', '-')}, start folder "
        f"{os.environ.get('CLAUDE_START_DIR', '-')}", name="launch")


def _default_start_dir(after_setup=False):
    """The folder the window opens as its project: --folder (passed only by
    an update's installer, reopening the window it closed), then
    CLAUDE_START_DIR (set by the launcher for extra windows), then for an
    installed build, or after first-run setup, the saved projects root or
    home. A frozen app must NEVER use os.getcwd(), which is its install
    directory, or Claude works on the app's own files. Nor must a source run
    inside a Mac app bundle (DevTools/make-mac-app.sh): Finder and the Dock
    start it in /."""
    restarted = restart.folder_argument(sys.argv[1:])
    if restarted:
        return restarted
    explicit = os.environ.get("CLAUDE_START_DIR")
    if explicit:
        return explicit
    in_app_bundle = ".app/Contents/MacOS/" in sys.executable
    if after_setup or getattr(sys, "frozen", False) or in_app_bundle:
        return settings.PROJECTS_ROOT.get() or os.path.expanduser("~")
    return os.getcwd()


def _open_main_window(remote_control, after_setup=False, opener=None):
    """`opener`: the window this one was opened from (`launcher.take_opener`)."""
    frame = MainFrame(cwd=_default_start_dir(after_setup),
                      remote_control=remote_control,
                      resume=restart.resume_argument(sys.argv[1:]))
    startup_trace.mark("window built")
    frame.Show()
    # Show() ALONE DOES NOT PUT THE WINDOW IN FRONT. Every window after the
    # first is its own process, and one with no input history is refused the
    # foreground, so it opens silently behind its launcher with the keyboard
    # still there. `accept_foreground` asks; `launcher.grant_foreground`,
    # called by whoever started this process, makes the ask work, unless the
    # user has gone on typing there.
    launcher.accept_foreground(frame)
    _trace_front("shown")
    # A second later as well: a window can reach the front and then lose it.
    wx.CallLater(1000, _settled, frame, opener)
    # AFTER the frame, which is what registers this process on the peers
    # pipe: the background counts the open windows from those pipes, and
    # asked a moment too early it finds none and stands down.
    sign_in.start_background()


def _trace_front(when):
    """Log whether this process has the front, and return whether it has."""
    front = foreground.front_window()
    startup_trace.front(os.getpid(), front, when)
    return front is not None and front[1] == os.getpid()


def _settled(frame, opener):
    if _trace_front("a second later") or opener is None or not frame:
        return
    name = os.path.basename(os.path.normpath(frame.cwd))
    threading.Thread(target=_say_open_behind, args=(opener, name),
                     name="open-behind", daemon=True).start()


def _say_open_behind(opener, name):
    """`name`'s window has opened behind the one it was asked for from, whose
    user has gone on typing there (`win.launcher.grant_foreground`). A window
    behind is silent, so the `opener` says it is ready, if that is still the
    one in front. Off the GUI thread: a process that does not answer holds
    the pipe for seconds."""
    peers.say_line(*opener, f"{name} is open. Press {SWITCH_KEYS} to go to it.")


def _start_after_setup(remote_control, reopen, done):
    """The first project window. In a new process when `reopen`, as macOS
    applies some permissions, Screen Recording among them, only to a process
    started after they were given; this one then ends with its last window,
    after `done()`."""
    if not reopen:
        _open_main_window(remote_control, after_setup=True)
        return
    from applog import log

    log("setup: reopening for the permissions given", name="setup")
    launcher.launch_new_instance(_default_start_dir(after_setup=True),
                                 remote_control=remote_control,
                                 handed_over=done)


def main():
    display_scaling.declare()
    hide_child_consoles()
    stop_bundle_leaking_to_children()

    # Before anything asks whether Claude Code exists: the native installer
    # leaves its folder off the user PATH, and without this a good install is
    # offered again on every launch.
    updater.ensure_path()

    _log_launch()
    background.keep_sign_in_entry()
    voice_log.clear_old_text()
    in_background = autostart.TRAY_ARG in sys.argv[1:]
    # Read and removed, so Claude Code and anything else started from this
    # window never sees it.
    remote_control = os.environ.pop(launcher.REMOTE_CONTROL_ENV, "") == "1"
    opener = launcher.take_opener()
    show_assistant = autostart.ASSISTANT_ARG in sys.argv[1:]
    background_lock = None
    if in_background:
        background_lock = claim_background()
        if background_lock is None:
            # One is already running, and it owns the assistant's window. This
            # copy was started because none answered a moment ago, so ask the
            # one that exists before standing down.
            if show_assistant:
                peers.show_assistant()
            return

    # Before anything can play a cue. Every window and the background Claudio
    # is its own process, so the cue preferences follow the saved file rather
    # than being read once.
    sounds.follow_saved_settings(paths.settings_stamp, paths.read_settings,
                                 settings.save)

    saved_windows.ignore()
    app = ClaudioApp()
    window_chrome.use_light_native_controls(app)
    window_chrome.name_app(app)
    focus_resync.start()
    dark_mode.set_theme(
        window_chrome.resolve_theme(settings.THEME.get()))
    if in_background:
        host = BackgroundHost()
        app.on_reopen = host.reopen
        if host.start(show_assistant=show_assistant):
            app.MainLoop()
    else:
        startup_trace.begin(_PROCESS_BEGAN)
        if launcher.FROM_SETUP_ARG in sys.argv[1:]:
            launcher.claim_foreground()
        if sign_in.setup_needed():
            welcome = WelcomeWindow(
                on_start=lambda reopen, done: _start_after_setup(
                    remote_control, reopen, done))
            welcome.Show()
            launcher.accept_foreground(welcome)
        else:
            _open_main_window(remote_control, opener=opener)
        app.MainLoop()
    # Every window is gone, so nothing freezes while a closed conversation's
    # Claude finishes stopping its background commands.
    engine.wait_for_shutdowns()
    if background_lock:
        background_lock.release()


if __name__ == "__main__":
    # An error escaping main() reaches crash_log's sys.excepthook too. Here,
    # never at import: the tests import main. The windowed build has no
    # stderr, so without it an unhandled error is lost.
    crash_log.install()
    main()
