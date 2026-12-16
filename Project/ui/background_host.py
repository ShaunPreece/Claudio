"""The background Claudio: one process holding up to two windows, the listener,
and what they share.

  - The Project Launcher, on the projects folder with Remote Control on.
  - The assistant, on its own folder in Documents, answering aloud.
  - The listener (`ui.voice_listener`): the microphone, the speech model and
    the global voice key, serving every Claudio window on the PC.

IT RUNS FOR ANY OF THREE REASONS, and ends when the last of them goes:

  - A sign-in feature is on. The launcher and the assistant start at
    sign-in and wait in the notification area whether or not a window is
    open.
  - Voice input is on and a Claudio window is open somewhere. The first
    window starts this process (`background.start_for_window`) and the last
    to close ends it, noticed by `peers.WindowWatch`.
  - The Assistant's window is on screen.

Whatever it runs for, it has a notification area icon, whose tooltip says
which of these it is running for (`tooltip`).

ONE PROCESS, NOT TWO. A second background instance would double the memory
of this one, and its claude.exe, for nothing. The windows are ordinary
MainFrames, so the assistant gets a transcript, approvals and history without
any code of its own for them.

App settings in any window changes the switches and then sends `reconfigure`
over the peers pipe, so windows come and go here without a restart.

THE ASSISTANT IS THE ONE WINDOW HERE MEANT TO BE LOOKED AT, and it outlives
the Voice Assistant switch. Assistant on any window's Projects menu asks for
it over the peers pipe (`peers.show_assistant`) and starts a
background for it when none is running. With every switch off, closing the
window ends the process.
"""

import os

import wx

import background
import foreground
import peers
import project_tools
import settings
from applog import log
from launcher import launch_new_instance
from ui import feature_switches
from ui import launcher_status_dialog as status_dialog
from ui import tray as tray_module
from ui.main_frame import ROLE_ASSISTANT, ROLE_LAUNCHER, MainFrame
from ui.tray import TrayIcon
from ui.voice_listener import VoiceListener


class BackgroundHost:
    def __init__(self):
        self.tray = None
        self.launcher = None
        self.assistant = None
        self._status = None
        self.listener = VoiceListener(self)
        # Voice input lasts as long as the windows it serves, so the last one
        # closing has to reach this process even when it crashed.
        self._watch = peers.WindowWatch(lambda: wx.CallAfter(self.apply))
        self._exiting = False
        # Switching the launcher off as the assistant comes on closes the
        # only window before the next one opens, which would otherwise end
        # the process.
        app = wx.GetApp()
        app.SetExitOnFrameDelete(False)
        # Sign-out, shutdown and an installer's Restart Manager ask with
        # WM_QUERYENDSESSION. wx's default answer closes top-level windows in
        # order with a veto allowed. The tray icon's hidden frame is first and
        # closes, leaving a dead icon; a background window then vetoes to hide
        # in the tray, so the answer is no and Setup reports it cannot close
        # Claudio. Handled here without Skip, the default never runs: nothing
        # closes and the answer is yes.
        app.Bind(wx.EVT_QUERY_END_SESSION, lambda _event: None)
        app.Bind(wx.EVT_END_SESSION, lambda _event: self.exit())
        # The assistant's callback first: on_reconfigure opens the pipe.
        peers.on_show_assistant(self._asked_for_assistant)
        peers.on_speak_aloud(self.speak_aloud)
        peers.on_drive(self.listener.drive_changed)
        peers.on_reconfigure(self._asked_to_reconfigure)

    def start(self, show_assistant=False):
        """False when there is nothing to host. `show_assistant`: the
        Assistant was asked for with both switches off, so its window is the
        only reason to run and is built before `apply` decides whether to."""
        if show_assistant:
            self.show_assistant()
        self.apply()
        if not self._exiting:
            self._watch.start()
        return not self._exiting

    def apply(self):
        """Bring the windows, the listener and the notification area icon
        into line with the switches and with what is open."""
        if self._exiting:
            return
        launcher = settings.PROJECT_LAUNCHER.get()
        assistant = settings.ASSISTANT.get()
        serving = self.serving_voice_input()
        if not (launcher or assistant or serving or self.assistant_open()):
            self.exit()
            return
        # A window that has just opened is not being waited on yet.
        self._watch.rearm()
        # The icon is there whenever this process runs, whatever it runs for.
        # Its hidden frame is also what keeps the message loop going:
        # wxPython's MainLoop returns at once in a process with no top-level
        # window, and voice input alone has none of its own.
        if self.tray is None:
            self.tray = TrayIcon(self, self.tooltip())
        if launcher and self.launcher is None:
            folder = project_tools.projects_root() or os.path.expanduser("~")
            self.launcher = MainFrame(cwd=folder, role=ROLE_LAUNCHER,
                                   background=self)
        elif not launcher and self.launcher is not None:
            self.launcher.close_for_good()
            self.launcher = None
        self.listener.apply(wanted=assistant or serving, assistant=assistant)
        self._follow_listener(assistant)
        self._update_tooltip()
        self._update_listing()

    def reopen(self):
        """The Dock icon clicked, or the app opened from Finder, on a Mac.
        macOS starts no second copy of a running app: it sends a reopen to
        the one already running, and the one started at login is this
        process. Its own window comes forward if one is on screen, and
        otherwise a conversation window opens, as a fresh launch would."""
        for frame in (self.assistant, self.launcher):
            if frame and frame.IsShown():
                frame.show_from_tray()
                return
        launch_new_instance(project_tools.projects_root()
                            or os.path.expanduser("~"))

    def _update_listing(self):
        """Listed among the apps to switch to only while a window of this
        process is on screen: with none, a Mac's Command+Tab offers an app
        with nothing in it. A window being shown lists it first
        (`MainFrame.show_from_tray`)."""
        foreground.set_listed(any(frame.IsShown() for frame in
                                  (self.assistant, self.launcher) if frame))

    def serving_voice_input(self):
        """Voice input is on and there is a Claudio window to serve, in
        another process or this one. Asked rather than remembered: windows
        come and go in other processes.

        The Assistant's window counts when it is on screen, since dictating
        into it is dictating into a Claudio window like any other.
        A window closing hides itself before asking, so it does not keep the
        process alive on its way out."""
        return settings.VOICE_INPUT.get() and (bool(peers.find())
                                                or self.assistant_open())

    def tooltip(self):
        """The icon's name, saying what this process is running for: the
        same reasons `apply` keeps it running by. Windows cuts a tooltip
        at 127 characters, and every reason at once fits."""
        reasons = []
        if settings.PROJECT_LAUNCHER.get():
            reasons.append("the Project Launcher")
        if settings.ASSISTANT.get():
            reasons.append("the Voice Assistant")
        if self.serving_voice_input():
            reasons.append("voice input for your open Claudio windows")
        elif self.assistant_open() and not settings.ASSISTANT.get():
            reasons.append("the Assistant's window")
        if not reasons:
            return tray_module.NAME
        if len(reasons) > 1:
            reasons[-2:] = [f"{reasons[-2]} and {reasons[-1]}"]
        return f"{tray_module.NAME}: {', '.join(reasons)}"

    def _update_tooltip(self):
        if self.tray is not None:
            self.tray.set_tooltip(self.tooltip())

    def tray_windows(self):
        """The notification area menu's items, as (label, action) pairs.
        The Assistant is always offered, since it can be opened whatever is
        running; it comes first when it is what the Voice Assistant runs for
        or its window exists, and otherwise after the launcher's status, so
        Enter on the icon opens the thing it is running for."""
        assistant = ("&Open the Assistant", self.show_assistant)
        items = []
        if self.launcher is not None:
            items.append(("Project &Launcher status...",
                          self.show_launcher_status))
        if self.assistant is not None or settings.ASSISTANT.get():
            items.insert(0, assistant)
        else:
            items.append(assistant)
        return items

    # ---- the Project Launcher's status -------------------------------------

    def show_launcher_status(self):
        if self._status is not None:
            self._status.Raise()
            return
        if self.launcher is None:
            return
        # No parent: turning the launcher off destroys its window, which
        # must not take an open dialog down with it.
        dlg = self._status = status_dialog.LauncherStatusDialog(
            None, self.launcher)
        try:
            answer = dlg.ShowModal()
        finally:
            dlg.Destroy()
            self._status = None
        if answer == status_dialog.ID_SHOW and self.launcher is not None:
            wx.CallAfter(self.launcher.show_from_tray)
        elif answer == status_dialog.ID_TURN_OFF:
            wx.CallAfter(self._turn_off_launcher)

    def _turn_off_launcher(self):
        """The status dialog's Turn off. When nothing else keeps this process
        running it ends with the launcher, taking the icon and its
        notifications with it, so that is said in a message box first: the
        one way left to be heard."""
        assistant = settings.ASSISTANT.get()
        if not (assistant or self.serving_voice_input()
                or self.assistant_open()):
            wx.MessageBox(
                "The Project Launcher is off. Nothing else is running in the "
                "background, so Claudio in the background closes too.",
                "Project Launcher", wx.OK | wx.ICON_INFORMATION)
            report = None
        else:
            def report(problem, note):
                self.notify("Claudio in the background", problem or note)
        feature_switches.apply(None, False, assistant, report=report)

    def notify(self, title, text):
        if self.tray is not None:
            self.tray.notify(title, text)
            return
        # No icon yet: the Assistant asked for before `apply` has run. The
        # window itself may not be up, so a message box is the last way left
        # to say anything at all.
        wx.MessageBox(text, title, wx.OK | wx.ICON_INFORMATION)

    def exit(self):
        if self._exiting:
            return
        self._exiting = True
        self._watch.stop()
        self.listener.stop()
        self._follow_listener(False)
        if self.launcher is not None:
            self.launcher.close_for_good()
            self.launcher = None
        self._drop_tray()
        app = wx.GetApp()
        if app is not None:
            app.ExitMainLoop()

    def _drop_tray(self):
        if self.tray is not None:
            self.tray.RemoveIcon()
            self.tray.Destroy()
            self.tray = None

    # ---- the Assistant ----------------------------------------------------

    def assistant_open(self):
        """Its window is on screen, which keeps this process running whatever
        the switches say."""
        return self.assistant is not None and self.assistant.IsShown()

    def still_wanted(self):
        """Whether anything would keep this process running once the window
        that is closing has gone. Asked by a background window as it closes,
        so the last one out ends the process rather than hiding with nothing
        left to run for."""
        return bool(settings.PROJECT_LAUNCHER.get() or settings.ASSISTANT.get()
                    or self.serving_voice_input())

    def show_assistant(self):
        """Put the assistant's window on screen and in front, building it if
        there is none. False only when its folder could not be made."""
        if self._exiting or self.build_assistant() is None:
            return False
        self.assistant.show_from_tray()
        self._update_tooltip()
        return True

    def window_hidden(self):
        """A background window has been closed into the tray. Called after
        the close has finished: `apply` can close the window for good."""
        if self.still_wanted():
            self.apply()
        else:
            self.exit()

    def _asked_to_reconfigure(self):
        """The switches have changed, or a window has opened or closed, on
        the peers listener thread. False once this process is on its way
        out, so whoever asked starts a background that will still be here."""
        if self._exiting:
            return False
        wx.CallAfter(self.apply)
        return True

    def _asked_for_assistant(self):
        """Assistant on another Claudio window's Projects menu, on the
        peers listener thread. True at once rather than once the window is up:
        this IS the background, so the window is its business either way. A
        caller left waiting while the window is built could give up and start
        a background of its own."""
        if self._exiting:
            return False
        wx.CallAfter(self.show_assistant)
        return True

    def speak_aloud(self, text):
        """A window the listen lock talks to, not in front where the screen
        reader cannot be handed its reply (VoiceOver), has it said here in
        the assistant's voice, already loaded, rather than load one of its
        own. Any thread. False with no voice running."""
        speaker = self.listener.speaker
        if speaker is None:
            return False
        speaker.say(text)
        return True

    def build_assistant(self):
        """The assistant's window, built if there is none and speaking if
        the listener has a voice. None when its folder could not be
        created."""
        if self.assistant is None:
            try:
                folder = background.assistant_folder()
            except OSError as exc:
                message = f"The Assistant's folder could not be created: {exc}"
                log(message, name="voice")
                self.listener.say(message)
                self.notify("Claudio Assistant", message)
                return None
            self.assistant = MainFrame(
                cwd=folder, role=ROLE_ASSISTANT, background=self,
                speaker=self._assistant_voice(settings.ASSISTANT.get()))
        return self.assistant

    def _assistant_voice(self, assistant_on):
        """The Assistant's window speaks only while the Voice Assistant is
        on. Voice input keeps the listener's speaker alive for its own lines,
        so the speaker existing says nothing about whether the Voice
        Assistant is on; handed to the window, it answers aloud and asks
        approvals aloud."""
        return self.listener.speaker if assistant_on else None

    def show_notice(self, hwnd, title, text, again):
        """`MainFrame.show_notice` over whichever of this process's own
        windows is `hwnd`, or None if neither is. Never on the GUI thread:
        it waits for the dialog to close."""
        for frame in (self.assistant, self.launcher):
            if frame:
                answer = frame.show_notice(hwnd, title, text, again)
                if answer is not None:
                    return answer
        return None

    def say_line(self, hwnd, text):
        """`MainFrame.say_line` for this process's own windows."""
        for frame in (self.assistant, self.launcher):
            if frame:
                said = frame.say_line(hwnd, text)
                if said is not None:
                    return said
        return None

    def take_spoken(self, hwnd, text, how=peers.SPOKEN_FRONT):
        """Offer spoken words to this process's own windows, for the
        listener. As `peers.take_prompts`'s taker answers."""
        return peers.first_taken(frame.take_spoken(hwnd, text, how)
                                 for frame in (self.assistant, self.launcher)
                                 if frame)

    def lock_state(self, hwnd, state):
        """`ListenLock.state` for this process's own windows."""
        return any(frame.listen_lock.state(hwnd, state)
                   for frame in (self.assistant, self.launcher) if frame)

    def _follow_listener(self, assistant_wanted):
        """Match the assistant's window to the listener as it is now: its
        voice, and whether it is still a reason to keep a hidden window.

        The window can be open long before the Voice Assistant is switched
        on, and the speaker is rebuilt whenever a voice setting
        changes, so the two are tied together here rather than at the
        build."""
        if self.assistant is None:
            return
        self.assistant.voice.speaker = self._assistant_voice(assistant_wanted)
        if assistant_wanted:
            return
        if self._exiting or not self.assistant.IsShown():
            self.assistant.close_for_good()
            self.assistant = None
