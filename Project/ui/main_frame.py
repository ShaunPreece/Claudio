"""The main application window: the menu bar, the conversation (the transcript,
message box, Send and Stop of ui.conversation) and a status bar. It owns
the engine and turns engine events into transcript entries, speech and cues.

Engine callbacks arrive on a background thread and are marshalled onto the GUI
thread with wx.CallAfter before anything touches a control.

Larger pieces of the window live beside it, each owning its own state:
claude_updates (checking, updating and installing Claude Code), app_updates
(Claudio's own updates), sign_in (Log in or change account), model_menus,
projects_menu, remote_control, history_load, usage, listen_lock, voice_turns
and window_chrome.

A window has one of three roles. An ordinary project window is the default.
The Project Launcher and the Assistant are windows of the background Claudio
(background_host), which owns their tray icon. The launcher stays hidden; the
Assistant is shown whenever it is asked for.
"""

import asyncio
import concurrent.futures
import os
import sys
import threading
import time
from typing import assert_never

import wx
from claude_agent_sdk import get_session_messages

import attach
import background as background_switches
import elicitation
import engine_events as ev
import features
import foreground
import launcher
import mcp_config
import mcp_servers
import paths
import peers
import permission_rules
import plan_usage
import project_tools
import reader_audio_permission
import rewind
import settings
import slash_commands
import sounds
import startup_trace
import stop_reader_permission
import tasks
import todo_list
import turn_end
import updater
from applog import log
from chat import detail as chat_detail
from chat import saving as chat_saving
from chat.speech import result_summary
from chat.tools import describe as describe_tool
from engine import ALLOW_FOR_CONVERSATION, Engine, refused
from focus_log import FocusLog
from history import (
    before,
    last_todo_write,
    list_recent_sessions,
    stringify_tool_result,
)
from locks import FolderLock, claim_another_window, claim_folder
from model_choice import EFFORT_DISPLAY, MODE_DISPLAY, mode_name, pretty_model
from paths import same_folder
from selfdrive import choices as drive_choices
from selfupdate import phrases as update_phrases
from spoken import count_of
from stream_log import StreamLog
from system_names import COMPUTER, EXIT_ITEM, OS_NAME, SHORTCUT_KEY, open_menu
from ui import (
    app_updates,
    background_dialog,
    claude_health,
    dark_mode,
    elicitation_dialog,
    feature_switches,
    native_transcript,
    notices,
    resume_trace,
    window_cycle,
)
from ui import window_chrome as chrome
from ui.about_dialog import AboutDialog
from ui.account_info_dialog import AccountInfoDialog
from ui.app_updates import CHECK_ITEM_MENU as CLAUDIO_CHECK_ITEM_MENU
from ui.app_updates import AppUpdates
from ui.approval_dialog import ID_ALWAYS, ApprovalDialog
from ui.attach_dialog import AttachDialog
from ui.browser import open_in_browser
from ui.claude_updates import (
    CHECK_ITEM_MENU,
    NOT_INSTALLED,
    PAUSED_FOR_UPDATE,
    REPORT_ITEM_MENU,
    ClaudeUpdates,
)
from ui.clipboard import copy_to_clipboard
from ui.commands_dialog import CommandsDialog
from ui.conversation import Conversation
from ui.copy_code_dialog import CopyCodeDialog
from ui.history_load import HistoryLoad
from ui.listen_lock import ListenLock
from ui.mcp_dialog import McpDialog
from ui.model_menus import ModelMenus
from ui.projects_menu import ProjectsMenu
from ui.remote_control import RemoteControl
from ui.rewind_dialog import RewindConfirmDialog, RewindDialog
from ui.session_dialog import SessionDialog
from ui.settings_dialog import SettingsDialog
from ui.sign_in import SignIn
from ui.take_over_dialog import ask_take_over
from ui.tasks_dialog import TasksDialog
from ui.text_dialog import TextDialog
from ui.usage import Usage
from ui.user_guide_dialog import UserGuideDialog
from ui.voice_turns import VoiceTurns
from ui.worker import run_off_ui, when_answered
from voice import commands as voice_commands
from voice import keys as voice_keys
from voice import policy as voice_policy
from voice import prompt as voice_prompt
from voice import trigger as voice_trigger


ID_STOP = wx.NewIdRef()
ID_SOUND_CUES = wx.NewIdRef()
ID_SPEAK_RESPONSES = wx.NewIdRef()
ID_TOOL_DETAIL = wx.NewIdRef()

ID_SEND_TO_BACKGROUND = wx.NewIdRef()

# Keys with no menu item to carry them: the switches App settings holds, and
# send to background's earlier key, kept so a hand used to it still works.
# Ctrl is Command on a Mac, and Command+Shift+Q is the Mac's own Log Out, so
# there the sound cue key takes the real Control key (wx's RawCtrl).
SOUND_CUES_KEY = ("RawCtrl+Shift+Q" if sys.platform == "darwin"
                  else "Ctrl+Shift+Q")
FRAME_KEYS = (
    ("Ctrl+Shift+B", ID_SEND_TO_BACKGROUND),
    (SOUND_CUES_KEY, ID_SOUND_CUES),
    ("Ctrl+Shift+S", ID_SPEAK_RESPONSES),
    ("Ctrl+Shift+F", ID_TOOL_DETAIL),
)
ID_CONTINUE_LAST = wx.NewIdRef()
ID_RESUME_PICK = wx.NewIdRef()
ID_CHECK_UPDATE = wx.NewIdRef()
ID_CLAUDE_REPORT = wx.NewIdRef()
ID_CHECK_APP_UPDATE = wx.NewIdRef()
ID_READ_STATUS = wx.NewIdRef()
ID_ACCOUNT_INFO = wx.NewIdRef()
ID_LOGIN_ACCOUNT = wx.NewIdRef()
ID_REMOTE_CONTROL = wx.NewIdRef()
ID_VOICE_ASSISTANT = wx.NewIdRef()
ID_PROJECT_LAUNCHER = wx.NewIdRef()
ID_NEW_CONVERSATION = wx.NewIdRef()
ID_USER_GUIDE = wx.NewIdRef()
ID_APP_SETTINGS = wx.NewIdRef()
ID_COPY_CODE = wx.NewIdRef()
ID_LINKS = wx.NewIdRef()
ID_FIND = wx.NewIdRef()
ID_FIND_NEXT = wx.NewIdRef()
ID_FIND_PREVIOUS = wx.NewIdRef()
# A Mac's own keys for finding again, beside F3, which the menu items carry.
if sys.platform == "darwin":
    FRAME_KEYS += (("Ctrl+G", ID_FIND_NEXT), ("Ctrl+Shift+G", ID_FIND_PREVIOUS))
ID_CYCLE_MODE = wx.NewIdRef()
ID_TOGGLE_BYPASS = wx.NewIdRef()
ID_SUPPORT = wx.NewIdRef()
ID_TUTORIAL = wx.NewIdRef()
ID_TASKS = wx.NewIdRef()
ID_TODO_LIST = wx.NewIdRef()
ID_SAVE_CONVERSATION = wx.NewIdRef()
ID_REWIND = wx.NewIdRef()
ID_ATTACH = wx.NewIdRef()
ID_MCP_SERVERS = wx.NewIdRef()
ID_PERMISSION_RULES = wx.NewIdRef()
ID_COMMANDS = wx.NewIdRef()

DETAIL_ANNOUNCED = {
    chat_detail.RESPONSES: "Showing responses only.",
    chat_detail.TOOL_LINES: "Showing one line for each tool.",
    chat_detail.FULL: "Showing the full conversation.",
}

# The terminal's interactive slash commands, which the SDK does not process
# (forwarded, "/clear" is sent as a literal prompt), each with what does its
# job here. Every other slash command goes to Claude unchanged.
OWN_COMMANDS = {
    "/remote-control": lambda frame: frame.remote.on_menu(),
    "/rc": lambda frame: frame.remote.on_menu(),
    "/clear": lambda frame: frame.new_conversation(),
    "/new": lambda frame: frame.new_conversation(),
    "/reset": lambda frame: frame.new_conversation(),
    "/help": lambda frame: frame._on_commands(),
    "/todos": lambda frame: frame._on_todo_list(),
    "/permissions": lambda frame: frame._on_permission_rules(),
    "/allowed-tools": lambda frame: frame._on_permission_rules(),
}

# Where somebody who wants to support Claudio's development is sent.
SUPPORT_URL = "https://slightperception.com/support/"
# Laurent de Fontenay's step by step tutorial, on the website.
TUTORIAL_URL = "https://slightperception.com/apps/claudio/tutorial/"

# Status bar fields. Field 0 is the STATE, "Ready" or "Working", and nothing
# else writes over it for long; field 1 is how long the current wait has been
# running. The rest are fixed reference fields, rewritten only when they
# change.
_SB_STATUS, _SB_ELAPSED, _SB_MODE, _SB_USAGE, _SB_MODEL = range(5)

# How often the elapsed field is rewritten.
#
# A STATUS BAR IS READ ON DEMAND, NOT ANNOUNCED, so a figure up to half a
# minute old costs nothing and anything faster is churn on a surface nobody is
# watching. Not on the Stop button either: renaming a focused button every
# second has it read again under anybody standing on it.
ELAPSED_EVERY = 30

def longest_status_texts():
    """The longest text each status bar field can show, in field order."""
    mode = max(MODE_DISPLAY.values(), key=len)
    effort = max(EFFORT_DISPLAY.values(), key=len)
    full = plan_usage.Snapshot("rejected", "five_hour",
                               [("five_hour", 1.0, None),
                                ("seven_day", 1.0, None)])
    return [WIDEST_STATE + LISTENING_STATUS,
            # Two hours: a turn that runs longer is rare enough to shorten.
            _elapsed_text(2 * 60 * 60 // ELAPSED_EVERY - 1),
            f"Mode: {mode}",
            plan_usage.brief(full, 100),
            f"Model: {pretty_model('claude-opus-5-5')} (last known), "
            f"{effort} effort"]


# The state field is sized from this, so no state text may be wider: a
# wider one squeezes every field on a narrow screen. Progress already shown
# in a dialog stays out of the bar (tests/test_listening_status.py).
WIDEST_STATE = "Turn stopped, see conversation"

# Added to the state field while the listen lock talks to the window, beside
# the message box's tint, which is never the only sign of it.
LISTENING_STATUS = ". Listen lock on"


def _elapsed_text(bucket):
    """The elapsed field's wording, from the number of whole ELAPSED_EVERY
    periods that have passed. Spoken aloud by a screen reader, so it reads as
    words rather than as a clock: "1 minute 30 seconds", not "1:30"."""
    # BLANK FOR THE FIRST PERIOD. A figure there would change the bar at the
    # start and end of every short reply, and a reader that echoes screen
    # changes (JAWS with Screen Echo on All) reads the bar around each one.
    if not bucket:
        return ""
    minutes, seconds = divmod(bucket * ELAPSED_EVERY, 60)
    if not minutes:
        return f"{seconds} seconds"
    said = count_of(minutes, "minute")
    return f"{said} {seconds} seconds" if seconds else said


# How often an open notice checks whether its listen lock has ended.
_NOTICE_WATCH_MS = 250


def _cancel_notice(title):
    log(f"notice '{title}' not answered in {peers.NOTICE_TIMEOUT:.0f}s, so "
        f"it is cancelled", name="voice")
    notices.cancel(title)


# ---- Self Drive --------------------------------------------------------------
#
# Self Drive exists only where `features.SELF_DRIVE` says so, and its modules
# are imported only there: each system's half is built on that system's own
# interfaces, and a system with no half has none to import.

def _drive_prompt():
    if not features.SELF_DRIVE:
        return ""
    from selfdrive import tools as sd_tools

    return sd_tools.CONVERSATION_PROMPT


def _is_drive_tool(tool_name):
    if not features.SELF_DRIVE:
        return False
    from selfdrive import tools as sd_tools

    return tool_name.startswith(f"mcp__{sd_tools.SERVER_NAME}__")


def _drive_settings(drive, saved):
    """App settings' Self Drive page, as the dialog takes it; nothing where
    there is no Self Drive, which leaves the page out."""
    if not features.SELF_DRIVE:
        return {}
    from selfdrive import preferences as sd_preferences

    return {"drive_from_chat": drive.allowed,
            "drive_mode": drive.default_mode,
            "drive_voice": sd_preferences.voice(),
            "drive_speed": settings.SELFDRIVE_SPEED.get(saved)}


def _drive_changes(dlg):
    """The Self Drive page's settings to save; none where there is no page."""
    if not features.SELF_DRIVE:
        return {}
    return {settings.SELFDRIVE_FROM_CHAT: dlg.drive_from_chat,
            settings.SELFDRIVE_CHAT_MODE: dlg.drive_mode,
            settings.SELFDRIVE_VOICE: (dlg.drive_voice
                                       or drive_choices.SYSTEM_DEFAULT_VOICE),
            settings.SELFDRIVE_SPEED: dlg.drive_speed}


def _apply_drive_settings(drive, dlg):
    from selfdrive import preferences as sd_preferences

    drive.allowed = dlg.drive_from_chat
    drive.default_mode = dlg.drive_mode
    # The voice is built afresh for each drive, so the next one picks these
    # up; a drive under way keeps its own.
    fresh = sd_preferences.options()
    drive.options.voice_name = fresh.voice_name
    drive.options.rate = fresh.rate
    if not dlg.drive_from_chat:
        drive.finish()


# Said when Claude has stopped by itself. The conversation is the folder's
# newest, so continuing the last one reopens it.
CARRY_ON = (f"To carry on with this conversation, press {SHORTCUT_KEY} "
            "Shift C.")

ROLE_PROJECT = "project"
ROLE_LAUNCHER = "launcher"
ROLE_ASSISTANT = "assistant"


STOP_READER_TITLE = "Stopping your screen reader"
STOP_READER_TEXT = (
    "Claudio can stop your screen reader when you start talking, so it does "
    f"not talk over you. For that, {OS_NAME} needs to let Claudio use "
    "Accessibility.\n\nChoose Continue, then Open System Settings in the "
    "next dialog, and turn on Claudio in the list. Everything else works "
    "without it, and the Permissions tab of App settings can do this later.")

READER_AUDIO_TITLE = "Hearing when VoiceOver finishes"
READER_AUDIO_TEXT = (
    "Claudio can tell when VoiceOver has finished speaking, so the parts of "
    "a long reply follow each other without a pause, and Self Drive moves "
    "on as soon as VoiceOver is done. For that, macOS needs to let Claudio "
    "use System Audio Recording. Claudio listens only to VoiceOver, only to "
    "tell when it is quiet, and records nothing.\n\nChoose Continue, then "
    "allow it in the next dialog. Everything else works without it, and the "
    "Permissions tab of App settings can do this later.")

class MainFrame(wx.Frame):
    # First heartbeat after this many seconds of a turn, so quick replies stay
    # silent; then one roughly every HEARTBEAT_EVERY seconds.
    HEARTBEAT_DELAY = 1
    HEARTBEAT_EVERY = 4

    def __init__(self, cwd, role=ROLE_PROJECT, remote_control=False,
                 background=None, speaker=None, resume=None):
        """`role`: ROLE_LAUNCHER is the Project Launcher, on the projects folder
        with Remote Control on, opening projects in windows of their own.
        ROLE_ASSISTANT is the Assistant, which, when there is a `speaker` (the
        Voice Assistant is on), answers what is said from any app through it.
        Both belong to `background`, the BackgroundHost; the launcher stays
        hidden and the Assistant is shown whenever it is asked for.
        `remote_control`: switch it on once ready, for a window the launcher
        opened. `resume`: a conversation id to reopen instead of starting a
        new one, for a window an update closed and restarted."""
        self.role = role
        self.launcher = role == ROLE_LAUNCHER
        # The user would not open a folder already open elsewhere: this
        # window closes itself and is never to be shown.
        self.refused = False
        self.background = background
        # Spoken prompts and replies; None in every window but the
        # assistant's, where it stands whether or not the assistant is
        # switched on, since it can be while the window is already open.
        self.voice = (VoiceTurns(self, speaker) if role == ROLE_ASSISTANT
                      else None)
        super().__init__(None, title=chrome.title_prefix())
        # Kept for checks made off the GUI thread.
        self._hwnd = foreground.own_handle(self)
        self._prompt_taker = None      # see take_spoken
        # Which reply "repeat" reads, as an index into the replies, or None
        # for the latest (`read_back`).
        self._reading_at = None
        self.listen_lock = ListenLock(self, self._hwnd)
        chrome.restore_frame_size(self)
        self.cwd = cwd
        self._exiting = False          # closing really closes, not hides
        self.engine = None             # set once the folder is claimed
        self._start_failed = False     # the latest engine never became ready
        self.session_id = None         # for resuming after an update
        # The conversation this window opens on, if not a new one, and why,
        # for the resume trace.
        self.resumed_at_launch = None
        self._launch_resume_reason = ""
        self._claim = None             # locks.WindowClaim on the current folder
        self._got_reply = False        # Claude produced output this turn
        self._reply_parts = []         # this turn's reply text, for plan approval
        self.tasks = tasks.TaskBoard() # this conversation's background tasks
        self._tasks_dialog = None      # the open TasksDialog, if any
        self._mcp_dialog = None        # the open McpDialog, if any
        self._mcp_asked = False        # its first report is on the way
        self._permission_rules_asked = False  # the window is on its way
        # Servers removed while this engine runs: the CLI goes on reporting
        # them until the conversation ends (see mcp_config).
        self._mcp_removed = set()
        # The slash commands the CLI lists, kept across engine restarts.
        self._cli_commands = []
        self.checkpoints = rewind.Checkpoints()  # prompts a rewind can reach
        # Typed while there was no session to take it (still connecting, or a
        # resumed conversation still loading); sent as soon as there is.
        self._send_queue = []
        # Decides whether Ctrl+N confirms: a sent message or resumed history.
        self._has_conversation = False
        self._welcome_msg = None       # held until the engine is ready
        self._welcome_lead = ""        # spoken ahead of it (show_welcome)
        self._voice_notice = None      # decided once (_voice_input_notice)
        self._mode_refused_at_start = None   # named in the held welcome
        self.usage = Usage(self)
        # Offered at most once each, so a repeat failure cannot loop a dialog.
        self._config_offer_made = False
        self._shim_fix_offered = False
        self._activated_once = False   # see _on_activate_app
        # Whether this frame is the active window, kept by _on_activate_app
        # for threads with no windows: IsActive asks Windows' GetActiveWindow,
        # which answers only for the calling thread's own windows, so from
        # the engine's thread it is always False, and on a Mac it asks AppKit,
        # which belongs to the main thread.
        self.in_front = False
        # Set to end the listen lock's notice while it is open (`withdraw_notice`).
        self._notice_withdrawn = None
        self._drive = None             # see the drive property
        self._drive_window = None      # built with it
        # One raw-message log for the window's life, shared by every engine
        # built here. Off unless enabled; see stream_log.py.
        self._stream_log = StreamLog()
        # Off unless enabled; see focus_log.py.
        self._focus_log = FocusLog()

        if self.launcher:
            self.models = ModelMenus(self,
                                     model_setting=settings.LAUNCHER_MODEL,
                                     effort_setting=settings.LAUNCHER_EFFORT)
        elif role == ROLE_ASSISTANT:
            self.models = ModelMenus(
                self, mode_setting=settings.ASSISTANT_PERMISSION_MODE)
        else:
            self.models = ModelMenus(self)
        self.updates = ClaudeUpdates(self)
        self.app_updates = AppUpdates(self)
        self.sign_in = SignIn(self)
        self.remote = (
            RemoteControl(self, auto=True, launcher=True)
            if self.launcher else RemoteControl(self, auto=remote_control))
        self.history = HistoryLoad(self)
        self.projects = ProjectsMenu(self)
        # The launcher's requests to open a project, newest first, as
        # "18:42  Hydra: opened." lines for its status dialog.
        self.open_log = []

        saved = settings.read_all()
        self._speak_responses = settings.SPEAK_RESPONSES.get(saved)
        self._detail = settings.tool_detail(saved)
        self._show_thinking = settings.SHOW_THINKING.get(saved)
        # The stored choice is kept apart from the resolved theme, so "system"
        # keeps following the system's own setting.
        self._theme_choice = settings.THEME.get(saved)
        self._theme = chrome.resolve_theme(self._theme_choice)
        chrome.apply_dark_titlebar(self, self._theme == "dark")
        self._show_path_in_title = settings.SHOW_PATH_IN_TITLE.get(saved)
        self._show_status_bar = settings.SHOW_STATUS_BAR.get(saved)

        # While a turn runs, a 1 second timer keeps the elapsed status field
        # current and plays a soft heartbeat during long quiet stretches.
        self._turn_start = None
        self._last_heartbeat = 0.0
        self._elapsed_bucket = None
        # The state field's text without the listen lock's part (`set_status`).
        self._status_text = ""
        self._listening = False
        self._activity_timer = wx.Timer(self)
        self.Bind(wx.EVT_TIMER, self._on_activity_tick, self._activity_timer)

        self.Bind(wx.EVT_CLOSE, self._on_close)
        self.Bind(wx.EVT_ACTIVATE, self._on_activate_app)
        window_cycle.watch(self)

        self._build_menu()
        self._build_body()
        self._focus_log.attach(self.GetHandle())
        if self._focus_log.enabled:
            self.transcript.set_focus_reporter(self._focus_log.event)
        self._build_accelerators()
        if self._detail != chat_detail.FULL:
            self.transcript.set_detail(self._detail)
        if self._show_thinking:
            self.transcript.set_show_thinking(True)

        self._build_status_bar()
        dark_mode.theme_frame(self)
        self.refresh_status_fields()
        if not self._show_status_bar:
            self._apply_show_status_bar(False)
        self.refresh_title()

        if background:
            # NO FOLDER LOCK. The launcher holds the projects folder from
            # sign-in onwards, which is where an ordinary Claudio window opens
            # too, so a lock would meet every normal start with "Folder already
            # open". The assistant's folder is opened as a project only to edit
            # its CLAUDE.md, which should not be refused either.
            pass
        elif not self._claim_folder(self.cwd):
            self.refused = True
            wx.CallAfter(self.Close)
            return
        else:
            self.refresh_title()
        # So an update started in another window can pause this one's Claude.
        peers.serve(self.updates)
        # A project opened from the phone that is already open here.
        if not background:
            peers.host_remote(self.remote.peer_turn_on)
        # Words spoken to the background's voice while this window is in
        # front. The background's own windows are where the voice lives.
        if not background:
            self._prompt_taker = self.take_spoken
            peers.take_prompts(self._prompt_taker, self._voice_description,
                               self.show_notice, self.listen_lock.state,
                               self.say_line)

        # Claudio ships no Claude Code of its own. Without one, no engine:
        # installing it is setup's (`welcome_window`) or the Claude menu's.
        if not updater.is_installed():
            # The background Claudio outlives the launch that installed
            # Claude Code: its PATH and its memoised lookup predate the
            # install, so a window it opens later looks again.
            updater.forget_detection()
            updater.ensure_path()
        if updater.is_installed():
            wx.CallAfter(claude_health.check_on_open, self)
            if resume:
                self._launch_resume_reason = "resume after a Claudio update"
                # Started by _startup_focus, through the same path as
                # Continue, once the window is up to show the conversation.
                self.resumed_at_launch = resume
            else:
                self.build_engine()
                self.set_status("Starting Claude...")
        else:
            self.set_status("Claude Code is not installed")

        # After Show: SetFocus on a window not yet shown leaves NVDA's focus
        # tracking half attached to the message box.
        wx.CallAfter(self._startup_focus)

    def start_claude(self):
        """Start this window's first Claude, with the welcome held until it
        reports ready."""
        self.show_welcome()
        self.build_engine()
        self.set_status("Starting Claude...")

    def build_engine(self, resume=None, skip_user_config=False, resume_at=None,
                     allowed_always=()):
        """Create and start this window's engine. Callbacks come back on a
        background thread."""
        self._start_failed = False
        engine = self.engine = Engine(
            # A replaced engine goes on reading while its background tasks are
            # stopped, so each event names the engine it came from.
            on_event=lambda event: wx.CallAfter(self._on_engine_event,
                                                engine, event),
            permission_handler=self._permission_handler,
            elicitation_handler=self._elicitation_handler,
            cwd=self.cwd,
            resume=resume,
            resume_at=resume_at,
            model=self.models.model,
            effort=self.models.effort,
            permission_mode=self.models.opening_mode(),
            stream_log=self._stream_log,
            skip_user_config=skip_user_config,
            mcp_servers={
                **({} if self.launcher else self._drive_tools()),
                project_tools.SERVER_NAME: project_tools.build_server(
                    lambda: self.remote.active,
                    on_open=self._log_open if self.launcher else None),
            },
            # The launcher opens projects and nothing else, which the CLI
            # enforces rather than the prompt merely asking for it: no
            # built-in tools, and none of the user's own MCP servers. NEVER A
            # LIST OF TOOLS TO BLOCK, which every new CLI tool slips past.
            # Without strict, the user's servers and the claude.ai connectors
            # come back.
            builtin_tools=([] if self.launcher else None),
            strict_mcp=self.launcher,
            system_prompt_extra=(_drive_prompt()
                                 + (project_tools.LAUNCHER_PROMPT
                                    if self.launcher else "")),
            # The assistant speaks a reply while it is still being written.
            stream_text=self.voice is not None,
            allowed_always=allowed_always,
        )
        self.usage.engine_replaced()
        self._mcp_removed = set()
        self.engine.start()
        if features.SELF_DRIVE:
            self.drive.borrow_engine(self.engine)
        if self.voice:
            self.voice.approvals.reset()
        self.listen_lock.reset()

    def _startup_focus(self):
        # Before the focus move: it brings the window to the front, which has
        # to happen first, and its sentence opens whatever this launch says.
        # The background window never reports, so the record waits for the
        # window the user sees.
        report = "" if self.background else self.app_updates.launch_report()
        # Focus is queued before the welcome, so it is in the message box
        # before content is added.
        self.transcript.focus_input()
        if self.resumed_at_launch:
            resume_trace.begin(self._launch_resume_reason)
            self.restart_engine(resume=self.resumed_at_launch, lead=report)
        elif self.engine:
            self.show_welcome(lead=report)
        else:
            if report:
                self.notify(report, speaker=app_updates.SPEAKER)
            # Never from the background: its windows are hidden. Setup has
            # just said why the install did not happen, so no question.
            if not self.background:
                self.notify(NOT_INSTALLED, "Not installed")
            return
        if self.background:
            # Hidden from sign-in, so nothing that opens a dialog.
            return
        self.updates.maybe_auto_check()
        self.app_updates.start()

    # ---- construction ----------------------------------------------------

    def _build_menu(self):
        menubar = wx.MenuBar()
        self.projects.build(menubar)

        session = wx.Menu()
        session.Append(ID_NEW_CONVERSATION, "New con&versation\tCtrl+N",
                       "Clear the chat and start a fresh conversation in this folder")
        session.Append(ID_CONTINUE_LAST, "&Continue last conversation\tCtrl+Shift+C",
                       "Resume the most recent conversation in this folder")
        session.Append(ID_RESUME_PICK, "&Resume a conversation...",
                       "Choose a previous conversation to resume")
        session.Append(ID_SAVE_CONVERSATION,
                       "&Save conversation as text...\tCtrl+S",
                       "Save the whole conversation, tool output included, "
                       "as a plain text file")
        session.AppendSeparator()
        self._remote_control_item = session.AppendCheckItem(
            ID_REMOTE_CONTROL,
            "Re&mote Control this conversation\tCtrl+Shift+R",
            "Let the Claude phone app or claude.ai/code carry on this "
            "conversation",
        )
        session.AppendSeparator()
        session.Append(ID_ATTACH, "&Insert a file...\tCtrl+Shift+I",
                       "Search the project for a file, or choose one from any "
                       "folder, to send to Claude with your message")
        session.Append(ID_COPY_CODE, "Cop&y code from Claude's reply\tCtrl+Shift+Y",
                       "Copy a command or code block from Claude's latest reply "
                       "to the clipboard")
        session.Append(ID_LINKS, "Open a lin&k from Claude's reply...\tCtrl+Shift+L",
                       "List the links in Claude's latest reply, or in the "
                       "message at the cursor, and open one in your browser")
        session.Append(ID_TASKS, "&Background tasks...\tCtrl+Shift+T",
                       "List the commands and agents Claude has running in "
                       "the background, read their output or stop one")
        session.Append(ID_TODO_LIST, "To-&do list...\tCtrl+Shift+D",
                       "Claude's list of steps for the job it is doing, and "
                       "how far through them it is")
        session.Append(ID_REWIND, "Re&wind...\tCtrl+Shift+Z",
                       "Go back to before one of your messages: the "
                       "conversation, Claude's file changes, or both")
        session.AppendSeparator()
        session.Append(ID_FIND, "&Find in the conversation...\tCtrl+F",
                       "Find text in the conversation, from the cursor")
        session.Append(ID_FIND_NEXT, "Find &next\tF3",
                       "Move to the next place the last search was found")
        session.Append(ID_FIND_PREVIOUS, "Find &previous\tShift+F3",
                       "Move to the previous place the last search was found")
        session.AppendSeparator()
        if self.launcher:
            # No Alt+F4 here: a menu accelerator takes the key before Windows
            # turns it into a close, and the launcher's Exit ends the whole
            # background, Assistant included. Without it, Alt+F4 is a close,
            # which `_on_close` turns into a hide.
            session.Append(wx.ID_EXIT, "E&xit Claudio in the background")
        else:
            session.Append(wx.ID_EXIT, EXIT_ITEM)
        menubar.Append(session, "&Sessions")

        claudem = wx.Menu()
        claudem.Append(
            ID_CHECK_UPDATE, CHECK_ITEM_MENU,
            "Check for a newer Claude Code and offer to install it. Claudio's "
            "own updates are separate")
        claudem.Append(
            ID_CLAUDE_REPORT, REPORT_ITEM_MENU,
            f"Show how Claude Code is installed on this {COMPUTER}, to read or "
            "copy for somebody helping you")
        account = wx.Menu()
        account.Append(ID_ACCOUNT_INFO, "&Account info...",
                       "Show the signed-in Claude account, plan and organisation")
        account.Append(ID_LOGIN_ACCOUNT, "&Log in or change account...",
                       "Sign in, or switch to a different Claude account")
        account.AppendSeparator()
        self.usage.build(account)
        claudem.AppendSubMenu(account, "Account and &usage")
        claudem.Append(ID_READ_STATUS, "Status repor&t\tCtrl+Shift+U",
                       "Say everything in the status bar: whether Claude is "
                       "ready or working, how long, the permission mode, your "
                       "usage and the model")
        claudem.AppendSeparator()
        claudem.Append(ID_MCP_SERVERS, "MCP se&rvers...\tCtrl+Shift+M",
                       "List the MCP servers Claude can use, with their "
                       "tools, and switch one off or on for this project")
        claudem.Append(ID_PERMISSION_RULES, "Permissi&on rules...",
                       "List the rules that let Claude use a tool without "
                       "asking, always ask, or never allow it, and where each "
                       "rule comes from")
        claudem.AppendSeparator()
        claudem.Append(ID_STOP, "&Stop what Claude is doing\tCtrl+.",
                       "Interrupt what Claude is currently doing, its reply or a "
                       "tool it is running")
        claudem.Append(ID_SEND_TO_BACKGROUND,
                       "Send the running command to the back&ground\tCtrl+B",
                       "Let a long command or agent carry on in the background, "
                       "so Claude stops waiting for it and you can talk to it")
        claudem.AppendSeparator()
        self.models.build(claudem, ID_CYCLE_MODE, ID_TOGGLE_BYPASS)
        menubar.Append(claudem, "&Claude")

        toolsm = wx.Menu()
        # The same switches as the Voice Assistant and Phone tabs of App
        # settings. Each opens a dialog that says what the feature is and what
        # state it is in, rather than toggling a tick that explains neither; see
        # ui/background_dialog.py.
        toolsm.Append(
            ID_VOICE_ASSISTANT, "&Voice Assistant...",
            "Ask the Assistant something out loud from anywhere")
        toolsm.Append(
            ID_PROJECT_LAUNCHER, "&Project Launcher...",
            f"Open projects on this {COMPUTER} from the Claude app on your phone or "
            "claude.ai/code")
        toolsm.AppendSeparator()
        toolsm.Append(ID_APP_SETTINGS, "App &settings...\tCtrl+,",
                      "Every app-wide preference: speech, sound cues, theme, "
                      "Self Drive, phone, voice and troubleshooting")
        menubar.Append(toolsm, "&Tools")

        helpm = wx.Menu()
        helpm.Append(ID_USER_GUIDE, "&User guide\tF1",
                     "How to use Claudio: setup and every menu explained")
        helpm.Append(ID_TUTORIAL, "Claudio &tutorial",
                     "Open a step by step guide to Claudio and to building "
                     "with Claude in your browser")
        helpm.Append(ID_COMMANDS, "&Commands...\tCtrl+Shift+H",
                     "Search the slash commands Claude can be given, read "
                     "what each does, and put one in your message")
        helpm.AppendSeparator()
        # Claudio's own version, not Claude Code's, which has an item of its
        # own in the Claude menu. The two live in different menus on purpose:
        # read aloud, the labels are nearly the same sentence.
        helpm.Append(ID_CHECK_APP_UPDATE,
                     f"{CLAUDIO_CHECK_ITEM_MENU}\t{update_phrases.KEY}",
                     "Check whether a newer version of Claudio exists, read "
                     "what changed, and install it if you want it")
        helpm.AppendSeparator()
        helpm.Append(ID_SUPPORT, "&Support this app",
                     "Open the page about supporting Claudio's development "
                     "in your browser")
        helpm.Append(wx.ID_ABOUT, "&About",
                     "What Claudio is, what it is for, and the version you have")
        menubar.Append(helpm, "&Help")

        self.SetMenuBar(menubar)

        self.Bind(wx.EVT_MENU_OPEN, self._on_menu_open)
        for handler, item_id in (
            (self._on_new_conversation, ID_NEW_CONVERSATION),
            (self._on_continue_last, ID_CONTINUE_LAST),
            (self._on_resume_pick, ID_RESUME_PICK),
            (self._on_copy_code, ID_COPY_CODE),
            (lambda _: self.transcript.choose_link(), ID_LINKS),
            (lambda _: self.transcript.find(), ID_FIND),
            (lambda _: self.transcript.find_again(1), ID_FIND_NEXT),
            (lambda _: self.transcript.find_again(-1), ID_FIND_PREVIOUS),
            (lambda _: self.exit_app(), wx.ID_EXIT),
            (self.updates.on_check, ID_CHECK_UPDATE),
            (self.updates.on_report, ID_CLAUDE_REPORT),
            (self.app_updates.on_check, ID_CHECK_APP_UPDATE),
            (self._on_account_info, ID_ACCOUNT_INFO),
            (self.sign_in.on_login_account, ID_LOGIN_ACCOUNT),
            (self._on_read_status, ID_READ_STATUS),
            (self._on_mcp_servers, ID_MCP_SERVERS),
            (self._on_permission_rules, ID_PERMISSION_RULES),
            (self._on_stop, ID_STOP),
            (self._on_tasks, ID_TASKS),
            (self._on_todo_list, ID_TODO_LIST),
            (self._on_save_conversation, ID_SAVE_CONVERSATION),
            (self._on_rewind, ID_REWIND),
            (self._on_attach, ID_ATTACH),
            (self._on_send_to_background, ID_SEND_TO_BACKGROUND),
            (self.remote.on_menu, ID_REMOTE_CONTROL),
            (self._on_voice_assistant, ID_VOICE_ASSISTANT),
            (self._on_project_launcher, ID_PROJECT_LAUNCHER),
            (self._on_user_guide, ID_USER_GUIDE),
            (self._on_commands, ID_COMMANDS),
            (self._on_app_settings, ID_APP_SETTINGS),
            (self._on_about, wx.ID_ABOUT),
            (self._on_support, ID_SUPPORT),
            (self._on_tutorial, ID_TUTORIAL),
            (self._on_toggle_sound, ID_SOUND_CUES),
            (self._on_toggle_speak, ID_SPEAK_RESPONSES),
            (self._on_cycle_detail, ID_TOOL_DETAIL),
        ):
            self.Bind(wx.EVT_MENU, handler, id=item_id)

    def _build_status_bar(self):
        """Five fields, each taking a share of the bar in proportion to the
        longest text it can show, measured in the bar's own font so the
        shares follow the DPI. A window wide enough shows every field whole;
        a narrower one shortens them all a little, rather than cutting the
        last one off."""
        texts = longest_status_texts()
        sb = self.CreateStatusBar(len(texts))
        # No menu help in the bar. wx writes a menu item's help into the
        # state field and later puts back a copy it saved, which can be
        # stale: on a Mac a shortcut key goes through the menu too, so
        # Status report would read an empty field, or "Ready" without the
        # listen lock. The field is written by `set_status` alone.
        self.SetStatusBarPane(-1)
        dc = wx.ClientDC(sb)
        dc.SetFont(sb.GetFont())
        margin = self.FromDIP(8)
        shares = [dc.GetTextExtent(text).width + margin for text in texts]
        # The resize grip, as wide as a scroll bar, sits in the last field,
        # and wx takes about half of it from that field's own share. The
        # whole width, or a wider margin, leaves another field short on a
        # 1920 pixel screen at 175%.
        grip = wx.SystemSettings.GetMetric(wx.SYS_VSCROLL_X, self)
        shares[-1] += max(grip, 0) // 2
        sb.SetStatusWidths([-share for share in shares])

    def _build_body(self):
        panel = wx.Panel(self)
        panel.SetBackgroundColour(wx.Colour(*chrome.PANEL_BG[self._theme]))
        v = wx.BoxSizer(wx.VERTICAL)
        self.transcript = Conversation(
            panel,
            on_send=self._on_typed,
            on_stop=self._on_stop,
            theme=self._theme,
            on_copy_code=self._copy_code_to_clipboard,
            on_code_list=self._on_code_list,
        )
        v.Add(self.transcript.widget, 1, wx.EXPAND)
        panel.SetSizer(v)

    def _apply_theme(self, choice):
        """Apply "system", "light" or "dark". The conversation, title bar,
        menus and status bar change at once; dialogs take it as they next
        open."""
        self._theme_choice = (choice if choice in chrome.THEME_CHOICES
                              else settings.THEME.default)
        self._theme = chrome.resolve_theme(self._theme_choice)
        dark_mode.set_theme(self._theme)
        self.transcript.widget.GetParent().SetBackgroundColour(
            wx.Colour(*chrome.PANEL_BG[self._theme])
        )
        self.transcript.set_theme(self._theme)
        chrome.apply_dark_titlebar(self, self._theme == "dark")
        dark_mode.theme_frame(self)
        self.Refresh()

    def _build_accelerators(self):
        entries = []
        for key, command in FRAME_KEYS:
            entry = wx.AcceleratorEntry(cmd=command)
            entry.FromString(key)
            entries.append(entry)
        self.SetAcceleratorTable(wx.AcceleratorTable(entries))

    # ---- input (called back from the transcript) -------------------------

    def _on_typed(self, text):
        """Typed and sent here, so the replies are read only while the window
        is in front: the listen lock's reading of them from another app
        ends."""
        self.transcript.end_away()
        self.send_message(text)

    def say_line(self, hwnd, text):
        """For the listen lock, from the listener's thread: `text` given to
        the screen reader as this window's own line. None if `hwnd` is not
        this frame; False if no window of this process is in front, where
        VoiceOver would not read it."""
        if hwnd != self._hwnd:
            return None
        if not sounds.in_foreground():
            return False
        wx.CallAfter(self.transcript.announce, text)
        return True

    def show_notice(self, hwnd, title, text, again):
        """For peers, on its thread, and for the background's own windows
        from the listener: `text` in a dialog over this frame, with a
        checkbox labelled `again`, ticked, returning once it is closed:
        (started, ticked), started being True for Start listening. None if
        `hwnd` is not this frame.

        UNANSWERED IN `peers.NOTICE_TIMEOUT`, IT IS CANCELLED: the asker has
        given up by then, so Start listening would start nothing. Cancelled
        too once the lock it asks about has ended (`withdraw_notice`)."""
        if hwnd != self._hwnd:
            return None
        closed = threading.Event()
        answer = []
        asked = time.monotonic()
        withdrawn = self._notice_withdrawn = threading.Event()

        def show():
            if withdrawn.is_set():
                # The lock ended before the dialog could open, and a
                # cancel sent then would find no dialog to close.
                log(f"notice '{title}' not shown: the listen lock has ended",
                    name="voice")
                closed.set()
                return
            # Rich for its checkbox: on Windows the system's own task
            # dialog, so a screen reader reads the text, the box and the
            # buttons as native.
            dialog = wx.RichMessageDialog(
                self, text, title, wx.OK | wx.CANCEL | wx.ICON_INFORMATION)
            dialog.SetOKCancelLabels("&Start listening", "Cancel")
            dialog.ShowCheckBox(again, True)
            log(f"notice '{title}' opening, "
                f"{time.monotonic() - asked:.1f}s after it was asked for",
                name="voice")
            # A timer, not CallAfter: Windows' task dialog runs its own
            # modal loop, which dispatches WM_TIMER but not wx's pending
            # events. Half a second lets the dialog come up first.
            wx.CallLater(500, notices.log_front, title)
            left = asked + peers.NOTICE_TIMEOUT - time.monotonic()
            timeout = wx.CallLater(max(1, int(left * 1000)), _cancel_notice,
                                   title)
            # Polled, for the same reason as the timeout: the news arrives on
            # another thread, and a CallAfter would wait out the dialog.
            watch = []

            def watch_withdrawn():
                if withdrawn.is_set():
                    log(f"notice '{title}' cancelled: the listen lock has "
                        f"ended", name="voice")
                    notices.cancel(title)
                    return
                watch[:] = [wx.CallLater(_NOTICE_WATCH_MS, watch_withdrawn)]

            # First checked once the dialog is up: a cancel before ShowModal
            # finds nothing to close and would stop the polling.
            watch[:] = [wx.CallLater(_NOTICE_WATCH_MS, watch_withdrawn)]
            try:
                answer.append((dialog.ShowModal() == wx.ID_OK,
                               dialog.IsCheckBoxChecked()))
            finally:
                timeout.Stop()
                for later in watch:
                    later.Stop()
                dialog.Destroy()
                closed.set()

        wx.CallAfter(show)
        if not closed.wait(peers.NOTICE_TIMEOUT + peers.NOTICE_GRACE):
            log(f"notice '{title}' still open after "
                f"{peers.NOTICE_TIMEOUT:.0f}s", name="voice")
        # Not answered in time: not started, and asked again next time.
        return answer[0] if answer else (False, True)

    def withdraw_notice(self):
        """The listen lock has ended: its notice, if open, is cancelled.
        Any thread."""
        withdrawn = self._notice_withdrawn
        if withdrawn is not None:
            withdrawn.set()

    def _voice_description(self):
        """For peers, on its thread: what the listen lock calls this window."""
        return {"hwnd": self._hwnd,
                "name": os.path.basename(os.path.normpath(self.cwd))}

    def send_message(self, text):
        text = (text or "").strip()
        if not text:
            return
        # Typed in a window the listen lock has left: its reply is wanted.
        self.transcript.end_quiet()
        own = OWN_COMMANDS.get(text.lower())
        if own:
            own(self)
            return
        # Mid-turn is NOT a reason to queue: the engine folds the prompt into
        # the running turn.
        if self._can_send_now():
            busy = bool(self.engine and self.engine.is_busy())
            if self._really_send(text):
                if busy:
                    self._announce_injected()
                return
        if self._start_failed:
            self._put_back(text)
            return
        self.queue_send(text)

    def _put_back(self, *messages):
        """`messages` back in the message box, ahead of anything typed since:
        Claude did not start, so nothing would ever send them from the
        queue."""
        typed = self.transcript.draft().strip()
        self.transcript.set_draft(
            "\n\n".join([*messages, typed] if typed else messages))
        if self.IsActive():
            # Puts the caret at the end.
            self.transcript.focus_input()
        # With no engine left, a new conversation starts none.
        again = (f" Press {SHORTCUT_KEY} N to try again." if self.engine
                 else "")
        lost = ("that was not sent. Your message is" if len(messages) == 1
                else f"{len(messages)} messages were not sent. They are")
        self.transcript.announce_away(
            f"Claude did not start, so {lost} back in the message box.{again}")

    def queue_send(self, text):
        """Hold `text` until Claude can take it, and say so."""
        self._send_queue.append((text, text))
        self._announce_queued()

    def send_launcher_opening(self):
        self.send_message(project_tools.LAUNCHER_OPENING)

    def send_spoken(self, text, after_turn=False):
        """Words the voice assistant heard: shown as said, sent with the
        spoken-style note. `after_turn`: a turn is being interrupted for
        them, so they wait for it to end rather than joining it."""
        prompt = (text, voice_prompt.wrap(text))
        if not after_turn and self._can_send_now() and self._really_send(*prompt):
            return
        if self._start_failed:
            self.voice.say("Claude did not start, so that was not sent.")
            return
        self._send_queue.append(prompt)
        if not after_turn:
            self.voice.say("Claude is not ready yet. That will be sent as "
                           "soon as it is.")

    def take_spoken(self, hwnd, text, how=peers.SPOKEN_FRONT):
        """For peers.take_prompts, on its thread, and for the background's
        own windows from the listener. Taken only when this frame
        itself was in front: with one of its dialogs up, the words were meant
        for that, and the assistant answers them instead. Sent as if typed,
        so the reply is spoken by the screen reader, which can stop it, and
        stays in the transcript to read again.

        `how` (peers `SPOKEN_*`): from the listen lock or from another app,
        `hwnd` is the project being talked to, so the words are taken
        whatever is in front now (`ListenLock.take`, `ListenLock.take_away`).

        WHILE A DRIVE IS ON, THE WORDS ARE THE DRIVE'S (`ListenLock.to_drive`),
        however they came, and its dialog or take over box in front takes
        them as this frame would. Taken for one of those, the answer is this
        frame's own handle, so the listener goes on talking to the project
        rather than to a dialog about to close."""
        if not self.takes_spoken_for(hwnd):
            return False
        wx.CallAfter(self.offer_stop_reader)
        if self._drive_active():
            wx.CallAfter(self.listen_lock.to_drive, text, how)
            return True if hwnd == self._hwnd else self._hwnd
        if how == peers.SPOKEN_AWAY:
            wx.CallAfter(self.listen_lock.take_away, text)
        elif voice_commands.read_back(text):
            wx.CallAfter(self.read_back, voice_commands.read_back(text))
        elif how == peers.SPOKEN_LOCK:
            wx.CallAfter(self.listen_lock.take, text)
        elif self.listen_lock.answer(text):
            # A permission asked aloud while the user was in another app.
            pass
        elif voice_commands.wants_stop(text):
            wx.CallAfter(self.voice.stop if self.voice else self.stop_by_voice)
        else:
            wx.CallAfter(self.send_message, text)
        return True

    def offer_stop_reader(self):
        """Once, the first time this window is spoken to, where the system
        asks: let Claudio stop the screen reader when the user starts
        talking. Only while this window is in front, where the system's own
        prompt comes up in front too; otherwise the next time."""
        if (not stop_reader_permission.NEEDED
                or settings.STOP_READER_OFFERED.get()
                or not self.IsActive() or stop_reader_permission.granted()):
            return
        settings.STOP_READER_OFFERED.save(True)
        dialog = wx.MessageDialog(self, STOP_READER_TEXT, STOP_READER_TITLE,
                                  wx.OK | wx.CANCEL | wx.ICON_INFORMATION)
        dialog.SetOKCancelLabels("&Continue", "Not now")
        try:
            go_on = dialog.ShowModal() == wx.ID_OK
        finally:
            dialog.Destroy()
        if go_on:
            stop_reader_permission.ask()

    def offer_reader_audio(self):
        """Once, before the system's own prompt for hearing the screen
        reader, which comes up the first time Claudio listens to it. Only
        while this window is in front with nothing over it and the screen
        reader is on; otherwise the next time it comes to the front."""
        if (not reader_audio_permission.NEEDED
                or settings.READER_AUDIO_OFFERED.get()
                or not self.IsActive() or chrome.behind_a_modal(self)
                or self._drive_active()
                or not reader_audio_permission.reader_on()):
            return
        settings.READER_AUDIO_OFFERED.save(True)
        dialog = wx.MessageDialog(self, READER_AUDIO_TEXT, READER_AUDIO_TITLE,
                                  wx.OK | wx.CANCEL | wx.ICON_INFORMATION)
        dialog.SetOKCancelLabels("&Continue", "Not now")
        try:
            go_on = dialog.ShowModal() == wx.ID_OK
        finally:
            dialog.Destroy()
        if go_on:
            reader_audio_permission.allow()

    def read_back(self, which):
        """"Repeat", "previous message" or "next message", said to this
        window: a reply read again, from a reading position that starts at
        the latest and goes back to it when a new reply comes in. Only
        Claude's replies count, which is what is listened for."""
        replies = self.transcript.replies()
        if not replies:
            self._read_aloud("There are no replies yet.")
            return
        last = len(replies) - 1
        at = last if self._reading_at is None else min(self._reading_at, last)
        if which == voice_commands.PREVIOUS:
            if at == 0:
                self._read_aloud("No earlier replies.")
                return
            at -= 1
        elif which == voice_commands.NEXT:
            if at == last:
                self._read_aloud("That is the latest reply.")
                return
            at += 1
        self._reading_at = at
        self._read_aloud(replies[at])

    def _read_aloud(self, text):
        """In the voice the window's replies are heard in: the assistant's
        own, or the screen reader's, cutting off whatever it is reading."""
        if self.voice and self.voice.speaker is not None:
            self.voice.silence()
            self.voice.say(text)
            return
        self.transcript.hush()
        self.transcript.announce_reply(text)

    def stop_by_voice(self):
        """"Stop" was said to this window: the Stop button's work, behind a
        cue rather than words, since the voice key has already cut off
        whatever was being said. True if there was something to stop."""
        sounds.play_full("voice_cancel")
        if not (self._drive_active()
                or (self.engine and self.engine.is_busy())):
            return False
        self._on_stop()
        return True

    def discard_queued(self):
        self._send_queue = []

    def _can_send_now(self):
        return bool(self.engine) and not self.history.loading

    def _really_send(self, text, wire=None):
        """Send `wire`, or the text itself, and echo the text. False, without
        echoing, if the engine refused."""
        if self.engine and self.engine.send(wire or text):
            self.append("You", text)
            self._has_conversation = True
            return True
        return False

    def _announce_injected(self):
        # Without this a mid-turn send is silent, and a user listening to a
        # reply stream past cannot tell it was accepted.
        # The status bar stays a state word; what happened is in the
        # conversation line below, where it can be read back.
        self.set_status("Working")
        self.transcript.announce("Message sent. Claude will answer it in this reply.")

    def _announce_queued(self):
        # Not echoed to the transcript: it has not been sent yet.
        n = len(self._send_queue)
        if self.engine and self.engine.stopped:
            msg = f"Message queued, but Claude has stopped. {CARRY_ON}"
        elif n <= 1:
            msg = "Message queued. It will be sent when Claude is ready."
        else:
            msg = f"Message queued. {n} messages waiting."
        # Heard from across the room too, when the listen lock sent it.
        self.transcript.announce_away(msg)

    def send_waiting(self):
        """Send what has been waiting for Claude. Queued messages go in order:
        the first opens a turn and the rest fold into it. A details command
        (ui/usage) goes only when no message did, so it never lands inside a
        turn. Stops at the first refusal, so a dropped connection cannot spin
        here."""
        sent = False
        while self._send_queue and self._can_send_now():
            if not self._really_send(*self._send_queue[0]):
                return
            self._send_queue.pop(0)
            sent = True
        if not sent:
            self.usage.send_waiting()

    def _on_stop(self, *_):
        if self._drive_active():
            # BOTH HALVES: abort() makes the stop audible and cuts short a
            # read in flight, as well as interrupting the engine.
            self._drive.abort()
            return
        if self.engine:
            self.engine.interrupt()
        # The queue is KEPT and sent when the interrupt lands, so Stop means
        # "abandon this, get on with what I typed next". A message typed
        # mid-turn was folded into the turn, so it is cancelled with it.
        n = len(self._send_queue)
        if n:
            self._say(f"Stopping. {count_of(n, 'queued message')} will be sent "
                      f"next.")
        else:
            self.set_status("Stopping...")

    # ---- thinking indicator ----------------------------------------------

    def _start_activity_timer(self):
        self._turn_start = time.monotonic()
        self._last_heartbeat = self._turn_start  # so the first tick waits HEARTBEAT_DELAY
        self.show_elapsed(0)
        if not self._activity_timer.IsRunning():
            self._activity_timer.Start(1000)

    def _stop_activity_timer(self):
        if self._activity_timer.IsRunning():
            self._activity_timer.Stop()
        self._turn_start = None
        self.show_elapsed(None)

    def _on_activity_tick(self, _event):
        if self._turn_start is None:
            return
        now = time.monotonic()
        elapsed = int(now - self._turn_start)
        self.show_elapsed(elapsed)
        # ONE THINKING CUE, NEVER TWO. A drive ticks on its own, so the window
        # stays quiet while one is on. Asked per tick because a drive begins
        # mid-turn.
        if self._drive_active():
            return
        if self.voice and self.voice.approvals.pending:
            # The question's own reminders say what is happening; a tick
            # would say Claude is working when it is waiting for an answer.
            return
        spoken = bool(self.voice and self.voice.active)
        delay, every = ((VoiceTurns.BLIP_DELAY, VoiceTurns.BLIP_EVERY) if spoken
                        else (self.HEARTBEAT_DELAY, self.HEARTBEAT_EVERY))
        # Timestamp-based, so a late or coalesced tick cannot drop or double one.
        if elapsed >= delay and now - self._last_heartbeat >= every:
            self._last_heartbeat = now
            if spoken:
                # Heard from another app, so never dimmed for being behind.
                sounds.play_heartbeat_full()
            else:
                sounds.play_heartbeat()

    # ---- permission handler (async, runs on the engine loop) -------------

    async def _permission_handler(self, tool_name, tool_input, ctx):
        if _is_drive_tool(tool_name):
            # SELF DRIVE ASKS FOR ITSELF. A driving step happens with the
            # target in front, so this dialog would open BEHIND it, unseen and
            # unheard, asking about a call the drive's own gate already asks
            # about in its own dialog. Not approving here is a deadlock.
            return True
        if tool_name.startswith(f"mcp__{project_tools.SERVER_NAME}__"):
            # Listing projects and opening a window change nothing on disk.
            return True
        if self.voice and self.voice.speaker and (self.voice.active
                                                  or not self.IsShown()):
            # A spoken turn, or nobody looking at the window: asked aloud.
            # Only with a voice to ask in: with the Voice Assistant off, the
            # Assistant's window is the only place to answer.
            return await self.voice.approvals.decide(
                tool_name, tool_input, [self.cwd],
                mcp_status=self.engine.mcp_status if self.engine else None)
        if self.listen_lock.on or self.listen_lock.spoken_to_away():
            # Talked to from across the room or from another app, where a
            # dialog is neither seen nor answered.
            return await self.listen_lock.decide(
                tool_name, tool_input,
                self.engine.mcp_status if self.engine else None)

        commands = tool_name in voice_policy.COMMANDS

        def run(opened):
            # A finished plan arrived this turn as reply text; the dialog shows
            # it as the focused content rather than the tool's JSON.
            plan_text = None
            if tool_name == "ExitPlanMode":
                plan_text = "\n\n".join(self._reply_parts).strip()
            # "For this conversation" means a rule for the tool, which for a
            # command would allow every command whatever it does: it offers
            # Auto mode instead, as a spoken "always" does (voice.policy).
            always_label = ("Use A&uto mode for this conversation" if commands
                            else "Allow for this &conversation")
            dlg = ApprovalDialog(self, tool_name, tool_input, plan_text=plan_text,
                                 always_label=always_label)
            opened(dlg)
            result = dlg.ShowModal()
            dlg.Destroy()
            if result != ID_ALWAYS:
                return result == wx.ID_OK
            if commands:
                # Commands already waiting are still asked about: they were
                # sent under the old mode, and approving them here would skip
                # the check Auto mode makes.
                self.models.set_for_conversation("auto")
                return True
            self.transcript.announce("Allowed for the rest of this conversation.")
            return ALLOW_FOR_CONVERSATION

        return await self._answer_from_dialog(
            run, "Approval request withdrawn.", fallback=False)

    async def _elicitation_handler(self, request):
        """An MCP server asking for input (`elicitation.Request`), answered
        in a dialog. Runs on the engine loop. Always a dialog, never asked
        aloud, even with the Voice Assistant or the listen lock on: a form is
        not a job for voice."""

        def run(opened):
            dlg = elicitation_dialog.dialog_for(self, request)
            opened(dlg)
            result = dlg.ShowModal()
            content = getattr(dlg, "content", None)
            dlg.Destroy()
            action = elicitation_dialog.action_for(result)
            if action == elicitation.ACCEPT and request.mode == "url":
                # Accepting a URL request is consent to open the page; the
                # server waits for whatever happens there, not for us.
                self.open_page(request.url, "the page", "MCP")
            return elicitation.answer(action, content)

        return await self._answer_from_dialog(
            run, "The MCP server's request was withdrawn.",
            fallback=elicitation.answer(elicitation.CANCEL))

    async def _answer_from_dialog(self, run, withdrawn, fallback):
        """Ask a question the CLI is waiting on, in a modal on the UI
        thread, and return the answer. Runs on the engine loop.

        `run(opened)` builds the dialog, passes it to `opened` so it can be
        withdrawn, shows it and returns the answer. `withdrawn` is said when
        the CLI takes the question back while the dialog is open. `fallback`
        is the answer if the dialog fails: a wx dialog built inside
        wx.CallAfter fails silently under pythonw, and an unanswered question
        stalls the turn for good."""
        loop = asyncio.get_event_loop()
        fut = loop.create_future()
        # Shared with withdraw(), both on the UI thread: the dialog, once open,
        # and whether the request was withdrawn before it got that far.
        state = {"dlg": None, "withdrawn": False}

        def settle(answer):
            if not fut.done():
                fut.set_result(answer)

        def opened(dlg):
            state["dlg"] = dlg

        def ask():
            if state["withdrawn"]:
                return
            if self.background and not self.IsShown():
                # A modal on a hidden window is a question nobody can see or
                # answer, and the turn waits on it. Reached when a background
                # window is closed with a turn still running.
                self.show_from_tray()
            sounds.play("approval")
            try:
                answer = run(opened)
            except Exception as exc:  # noqa: BLE001 - logged, and the CLI still gets an answer
                log(f"dialog for the CLI failed: {exc!r}", name="dialogs")
                answer = fallback
            finally:
                state["dlg"] = None
            self.transcript.focus_input()
            loop.call_soon_threadsafe(settle, answer)

        def withdraw():
            state["withdrawn"] = True
            if state["dlg"] is None:
                return
            state["dlg"].EndModal(wx.ID_CANCEL)
            self._say("Answered from Remote Control." if self.remote.active
                      else withdrawn)

        wx.CallAfter(ask)
        try:
            return await fut
        except asyncio.CancelledError:
            # The CLI withdrew the request: answered on the phone during a
            # Remote Control session, or the turn was stopped. A dialog left
            # open would ask about something already settled.
            wx.CallAfter(withdraw)
            raise

    # ---- engine events ---------------------------------------------------

    def _on_engine_event(self, engine, event):
        if engine is self.engine:
            self.apply_event(event)

    def drop_engine(self):
        """Shut this window's Claude down. Nothing it still reports is heard
        (`_on_engine_event`), the end of a turn or a background task
        included, so both are ended here."""
        if not self.engine:
            return
        self.engine.shutdown()
        self.engine = None
        in_turn = self._turn_start is not None
        self._end_turn()
        # Every task lives in the CLI process that is ending.
        self.tasks.clear()
        if self._tasks_dialog:
            self._tasks_dialog.refresh()
        if in_turn:
            # An update question held for the reply, once whatever this is
            # part of has finished.
            wx.CallAfter(self.app_updates.ask_waiting)

    def apply_event(self, event: ev.EngineEvent):
        if self.history.defer(event):
            return
        match event:
            case ev.Ready():
                self._on_ready()
            case ev.Status(text):
                self.set_status(text)
            case ev.Models(models, configured):
                # Arrives just before Ready. A welcome still held is re-worded
                # with the confirmed model and speaks it, so no separate
                # announcement races it.
                held = bool(self._welcome_msg)
                self.models.apply_cli_models(models, configured,
                                             announce=not held)
                if held:
                    self._welcome_msg = self._welcome_text()
            case ev.Commands(commands):
                self._cli_commands = commands
            case ev.ModelResolved(model):
                # The concrete model behind a reply, authoritative over an
                # alias.
                self.models.note_resolved(model)
            case ev.Busy(busy):
                self._on_busy(busy)
            case ev.AssistantText(text, idle):
                self._on_assistant_text(text, idle)
            case ev.CommandOutput():
                # Typed, a command's output is shown like a reply.
                if not self.usage.take_output(event):
                    self._on_assistant_text(event.text, event.idle)
            case ev.TextDelta(text, idle):
                if self.voice:
                    self.voice.on_delta(text, idle)
            case ev.TextBlockEnd(idle):
                if self.voice:
                    self.voice.on_block_end(idle)
            case ev.Thinking(text, idle):
                self._on_thinking(text, idle)
            case ev.ToolUse():
                self._on_tool_use(event.name, event.input, event.idle)
            case ev.ToolResult(content, is_error, idle):
                text = stringify_tool_result(content, is_error)
                if text:
                    self._on_tool_result(text, idle)
            case ev.System():
                self._on_system_event(event)
            case ev.Task():
                self._on_task(event)
            case ev.Prompt(uuid, text):
                self.checkpoints.add(uuid, text)
            case ev.RemotePrompt(text):
                self._on_remote_prompt(text)
            case ev.PermissionMode(mode):
                # With the welcome still held, this is the CLI starting in
                # another mode than the one asked for: the welcome is re-worded
                # to say so, as for Models, rather than contradicted a moment
                # later.
                if self._welcome_msg:
                    self._mode_refused_at_start = self.models.started_in(mode)
                    self._welcome_msg = self._welcome_text()
                else:
                    self.models.note_cli_mode(mode)
            case ev.PermissionModeRefused(mode, now, reason):
                sounds.play("error")
                self.models.mode_refused(mode, now, reason)
            case ev.ModelRefused(model, now, replaced, reason):
                sounds.play("error")
                self.models.model_refused(model, now, replaced, reason)
            case ev.RateLimit(raw):
                self.usage.note_plan(raw)
            case ev.TurnResult():
                self._on_turn_complete(event)
            case ev.Error(message):
                sounds.play("error")
                self.append("Error", message)
                self.set_status("Error, see conversation")
            case ev.StartFailed(message):
                self._start_failed = True
                sounds.play("error")
                self.append("Error", message)
                self.set_status("Error, see conversation")
                waiting, self._send_queue = self._send_queue, []
                if waiting:
                    # As shown, not as sent: spoken words carry a note.
                    self._put_back(*(shown for shown, _prompt in waiting))
                claude_health.check(self, claude_health.SESSION_FAILED)
            case ev.Stopped(reason):
                sounds.play("error")
                because = f": {reason.rstrip('.')}" if reason else ""
                self.alert(f"Claude has stopped{because}. {CARRY_ON}",
                           "Error")
                self.set_status("Claude has stopped")
            case ev.StartupTimeout():
                self._offer_config_free_restart()
            case ev.CliShimBlocked(path):
                self._report_shim_unresolved(path)
            case _:
                # Unreachable while every type in EngineEvent has a case, which
                # pyright checks here. Raised, so crash.log names the event.
                assert_never(event)

    def _on_ready(self):
        resume_trace.finished(resume_trace.READY, "the CLI reports ready")
        startup_trace.finished("Claude ready")
        self.set_status("Ready")
        # Before any turn there is already a context: the system prompt,
        # the tools and the CLAUDE.md files. Asking now means the field
        # has a figure from the start rather than after the first reply.
        self.usage.refresh_context()
        # Focus is re-asserted now NVDA has settled on the document: the
        # refocus inside focus_input cures a message box whose caret tracking
        # attached only halfway at startup.
        self.speak_held_welcome(focus=True)
        self.send_waiting()
        self.remote.on_ready()

    def _on_busy(self, busy):
        if not busy:
            self._end_turn()
            self.usage.refresh_context()
            self.send_waiting()
            # An update question waits for a reply to finish, since
            # installing would end it.
            self.app_updates.ask_waiting()
            return
        if self.voice:
            self.voice.on_busy(True)
        self.models.turn_began()
        self.transcript.set_busy(True)
        if self._drive is not None:
            self._drive.turn_began()
        if self._drive_active():
            self._drive.set_busy(True)
        self._got_reply = False
        self._reply_parts = []
        sounds.play("working")
        self._start_activity_timer()

    def _end_turn(self):
        """Put everything that follows a turn back to rest. Harmless with no
        turn under way."""
        if self.voice:
            # First: a spoken prompt queued behind an interrupted turn is
            # sent next, and must find the interruption already over.
            self.voice.on_busy(False)
        self.transcript.set_busy(False)
        if self._turn_start is not None and self._drive_active():
            # The turn is over, so the machine goes back: handback spoken,
            # focus restored, watcher stopped. The drive stays open, so a
            # follow-up keeps its target.
            self._drive.notify_turn_ended()
        self._stop_activity_timer()
        self.usage.turn_ended()
        self.tasks.end_turn()

    def _on_assistant_text(self, text, idle):
        self._got_reply = True
        # "Previous message" counts back from the newest reply again.
        self._reading_at = None
        self._reply_parts.append(text)
        # Idle output answers a background task, not what the user just typed,
        # so it is labelled to never read as a reply to the wrong message.
        spoken = self.append("Claude (background)" if idle else "Claude", text)
        if self._drive_active() and not idle:
            # THE WINDOW'S SPEECH STANDS DOWN WHILE A DRIVE IS ON. Nothing here
            # can be heard with another app in front, and only the LAST thing
            # in a turn is worth reading out. The drive speaks it at the end,
            # in its own voice, after silencing the screen reader.
            self._drive.note_text(text)
            return
        if self.voice and self.voice.active and not idle:
            # Already spoken sentence by sentence as it streamed in.
            return
        # Each message is spoken as it arrives, in the words it is shown in.
        if self._speak_responses:
            sounds.play("reply")
            if idle:
                spoken = "Background update: " + spoken
            self.transcript.announce_reply(spoken)
        elif idle:
            # With speech off a reply is signalled by the end-of-turn cue and
            # focus move, which a background update never gets. Without this
            # cue it arrives with no signal at all.
            sounds.play("reply")

    def _on_thinking(self, text, idle):
        self._got_reply = True
        spoken = self.append(
            "Claude (background thinking)" if idle else "Claude (thinking)", text)
        # Spoken whenever it is shown, because Claude sometimes answers the
        # user in thinking.
        if self._speak_responses and self._working_heard(idle):
            label = "Background thinking: " if idle else "Thinking: "
            self.transcript.announce_reply(label + spoken)

    def _on_tool_use(self, name, tool_input, idle):
        self._got_reply = True
        self.checkpoints.note_tool(name)
        spoken = self.append(
            "Claude (background tool)" if idle else "Claude (tool)",
            describe_tool(name, tool_input))
        if self._drive_active() and not idle:
            self._drive.note_tool(name)
        if self._working_heard(idle):
            # The cue goes with the request only: a result follows every
            # request, and two cues per tool would double a busy turn's noise.
            sounds.play("tool")
            if self._speak_responses:
                label = "Background: " if idle else ""
                self.transcript.announce_reply(label + spoken)

    def _on_tool_result(self, text, idle):
        spoken = self.append(
            "Tool result (background)" if idle else "Tool result", text)
        if self._speak_responses and self._working_heard(idle):
            label = "Background result: " if idle else "Result: "
            self.transcript.announce_reply(label + result_summary(spoken))

    def _working_heard(self, idle):
        """Whether Claude's working (thinking, tool requests and results) is
        signalled as it arrives, by cue and, with Speak responses, speech.

        Only what is on screen: a sighted user sees these lines, and what
        the detail level hides is not there to see. Never during a drive, which
        speaks only the turn's last reply, nor in a spoken conversation, whose
        voice would be talked over by the screen reader."""
        if not self.transcript.newest_shown() or self._drive_active():
            return False
        return not (self.voice and self.voice.active and not idle)

    def _on_remote_prompt(self, text):
        """A message typed on the phone or at claude.ai/code. Its turn is
        already open; this shows and speaks what was asked, which the reply
        would otherwise answer out of nowhere."""
        if not text:
            return
        self._has_conversation = True
        spoken = self.append("You, remotely", text)
        if self._speak_responses:
            # The reply queue, so the reply that follows is read after it
            # rather than cutting it off.
            self.transcript.announce_reply("Remote message: " + spoken)

    def _on_system_event(self, event: ev.System):
        subtype, data = event.subtype or "", event.data
        if subtype == "init":
            sid = data.get("session_id")
            if sid:
                self.session_id = sid
            # Only an early hint: some CLI versions report the alias here. The
            # concrete id on each reply refines it.
            self.models.note_resolved(data.get("model"))
        elif subtype == "bridge_state":
            self.remote.on_bridge_state(data.get("state"))
        elif "compact" in subtype:
            # Compaction produces no reply text, so without this the user hears
            # a long think and then nothing. Counted as output, so the
            # end-of-turn "Done" does not fire as well.
            trigger = (data.get("compact_metadata") or {}).get("trigger")
            who = ("You compacted the conversation" if trigger == "manual"
                   else "The conversation was automatically compacted")
            msg = f"{who} to free up space. Your visible history here is unchanged."
            self._got_reply = True
            self.append("System", msg)
            if self._speak_responses:
                self.transcript.announce(msg)

    # ---- background tasks ------------------------------------------------

    def _on_task(self, event: ev.Task):
        change = self.tasks.apply(event.subtype, event.data)
        if self._tasks_dialog:
            self._tasks_dialog.refresh()
        if change is None:
            return
        text = tasks.announcement(change)
        self.append("System", text)
        if change.kind == "ended":
            sounds.play("error" if change.task.state == "failed" else "task_done")
        if self._drive_active():
            return
        # A move is spoken whatever Speak responses says: it answers
        # Ctrl+B, or tells of a command the CLI stopped waiting for.
        if change.moved:
            self.transcript.announce(text)
        elif self._speak_responses:
            # The reply queue, so a reply being read is not cut off.
            self.transcript.announce_reply(text)

    def _on_save_conversation(self, _event=None):
        # Off the menu's own handling, which is still unwinding (see
        # AppUpdates.on_check).
        wx.CallAfter(self._save_conversation)

    def _save_conversation(self):
        messages = self.transcript.messages()
        # Claudio's own notices, such as the welcome, are not a conversation.
        if not any(m.kind in ("you", "claude", "claude-bg") for m in messages):
            self._say("There is no conversation to save yet.")
            return
        # Documents, not the project folder: a conversation saved inside a
        # repository is one commit away from being published with it.
        dlg = wx.FileDialog(
            self, "Save conversation as text",
            defaultDir=wx.StandardPaths.Get().GetDocumentsDir(),
            defaultFile=chat_saving.suggested_name(self.cwd),
            wildcard="Text files (*.txt)|*.txt|All files (*.*)|*.*",
            style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT)
        try:
            if dlg.ShowModal() != wx.ID_OK:
                self.transcript.focus_input()
                return
            path = dlg.GetPath()
        finally:
            dlg.Destroy()
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(chat_saving.conversation_text(messages))
        except OSError as exc:
            sounds.play("error")
            self.notify(f"Could not save the conversation. {exc.strerror or exc}")
            return
        self._say(f"Saved as {os.path.basename(path)}.")
        self.transcript.focus_input()

    def _on_todo_list(self, _event=None):
        # Off the menu's own handling, which is still unwinding (see
        # AppUpdates.on_check).
        wx.CallAfter(self._show_todo_list)

    def _show_todo_list(self):
        session_id, cwd = self.session_id, self.cwd
        todos = self.engine.todos if self.engine else None

        def read():
            items = todo_list.read_tasks(session_id)
            if items:
                return items
            # A CLI that keeps the list in TodoWrite calls: the engine has the
            # latest of this run, and a resumed or rewound conversation's is
            # in its saved history.
            listed = todos
            if listed is None and session_id:
                listed = last_todo_write(
                    get_session_messages(session_id, directory=cwd))
            return todo_list.from_todo_write(listed)

        # Off the UI thread: a profile folder can be slow, and the window and
        # the screen reader would wait on it.
        run_off_ui(read, self._todo_list_read, self._todo_list_failed,
                   owner=self, name="read the to-do list")

    def _todo_list_read(self, items):
        text = todo_list.describe(items)
        if not items:
            self._say(text)
            return
        self._show_modal(TextDialog, "To-do list", "Claude's to-do list.",
                         "&Tasks:", text, (600, 420))

    def _todo_list_failed(self, _exc):
        sounds.play("error")
        self._say("Claude's to-do list could not be read.")

    def _on_tasks(self, _event=None):
        # Off the menu's own handling, which is still unwinding (see
        # AppUpdates.on_check).
        wx.CallAfter(self._show_tasks)

    def _show_tasks(self):
        if self._tasks_dialog:
            return
        if not self.tasks.background():
            msg = "No background tasks in this conversation."
            if self.tasks.foreground_running():
                msg += (f" Claude is running a command now: {SHORTCUT_KEY} B "
                        "sends it to the background.")
            self._say(msg)
            return
        dlg = TasksDialog(self, self.tasks, self._read_task_output, self._stop_task)
        self._tasks_dialog = dlg
        try:
            dlg.ShowModal()
        finally:
            self._tasks_dialog = None
            dlg.Destroy()

    def _read_task_output(self, task_id):
        if self.engine:
            self._ask_about_task(
                self.engine.task_output(task_id),
                lambda: f"Could not read the output of {self._task_name(task_id)}.",
                lambda answer: self._show_task_output(self._task_name(task_id),
                                                      answer))

    def _stop_task(self, task_id):
        # The ending arrives as a task message, which rewrites the row.
        if self.engine:
            self._ask_about_task(
                self.engine.stop_task(task_id),
                lambda: f"Could not stop {self._task_name(task_id)}.")

    def _on_send_to_background(self, _event=None):
        if not (self.engine and self.tasks.foreground_running()):
            msg = "Claude is not running a command right now."
            self._say(msg)
            return
        # Answered by an is_backgrounded patch for each task moved, which
        # _on_task announces.
        self._ask_about_task(self.engine.background_foreground_tasks(),
                             lambda: "Could not send it to the background.")

    def _task_name(self, task_id):
        task = self.tasks.get(task_id)
        return task.description if task else "the task"

    def _ask_about_task(self, answer, failure, done=None):
        """`done(answer)` once the engine answers, or `failure()`'s sentence
        and the reason said if it could not."""
        when_answered(answer, done or (lambda _answer: None),
                      lambda exc: self._task_failed(f"{failure()} {exc}"),
                      owner=self)

    def _task_failed(self, msg):
        sounds.play("error")
        if self._tasks_dialog:
            # This window is not active behind the dialog, and an inactive
            # window raises no speech.
            wx.MessageBox(msg, "Background tasks", wx.OK | wx.ICON_ERROR,
                          self._tasks_dialog)
        else:
            self.notify(msg)

    # ---- slash commands ----------------------------------------------------

    def _on_commands(self, _event=None):
        # Off the menu's own handling, which is still unwinding (see
        # AppUpdates.on_check).
        wx.CallAfter(self._show_commands)

    def _show_commands(self):
        dlg = CommandsDialog(self, slash_commands.all_commands(self._cli_commands),
                             claude_listed=bool(self._cli_commands))
        try:
            chosen = dlg.chosen if dlg.ShowModal() == wx.ID_OK else None
        finally:
            dlg.Destroy()
        if chosen is None:
            self.transcript.focus_input()
        elif chosen.action:
            # After the focus has settled from the dialog closing, or a
            # dialog this opens never has its first control read.
            wx.CallAfter(self._command_actions()[chosen.action])
        else:
            self.transcript.set_draft(
                slash_commands.put_in_draft(self.transcript.draft(), chosen))
            self.transcript.focus_input()

    def _command_actions(self):
        """What each of slash_commands.CLAUDIO_COMMANDS runs."""
        return {
            "rewind": self._on_rewind,
            "resume": self._on_resume_pick,
            "tasks": self._on_tasks,
            "todos": self._on_todo_list,
            "remote_control": self.remote.on_menu,
            "login": self.sign_in.on_login_account,
            "account": self._on_account_info,
            "permissions": self._on_permission_rules,
        }

    # ---- permission rules --------------------------------------------------

    def _on_permission_rules(self, _event=None):
        if not self.engine:
            self._say("Claude is not running, so there are no permission "
                      "rules to show.")
            return
        self._say("Getting permission rules.")
        # A second press while the first is out opens no second window.
        if self._permission_rules_asked:
            return
        self._permission_rules_asked = True
        when_answered(self.engine.request_permission_rules(),
                      self._show_permission_rules,
                      self._permission_rules_failed, owner=self)

    def _show_permission_rules(self, state):
        self._permission_rules_asked = False
        self._show_modal(TextDialog, "Permission rules",
                         "Permission rules for this conversation.", "&Rules:",
                         permission_rules.report(state), (680, 500))

    def _permission_rules_failed(self, exc):
        self._permission_rules_asked = False
        sounds.play("error")
        self.notify(f"Could not get the permission rules. {exc}")

    # ---- MCP servers -------------------------------------------------------

    def _on_mcp_servers(self, _event=None):
        # Off the menu's own handling, which is still unwinding (see
        # AppUpdates.on_check).
        wx.CallAfter(self._ask_mcp_servers)

    def _ask_mcp_servers(self):
        """Ask for the report the dialog opens with, so its list is full as
        it takes focus."""
        if self._mcp_dialog or self._mcp_asked:
            return
        if not self.engine:
            self._say("Claude is not running, so there are no MCP servers "
                      "to show.")
            return
        self._mcp_asked = True
        self._say("Getting MCP servers.")
        when_answered(self.engine.request_mcp_status(), self._show_mcp,
                      self._mcp_status_failed, owner=self)

    def _mcp_status_failed(self, exc):
        self._mcp_asked = False
        sounds.play("error")
        self.notify(f"Could not get the MCP servers. {exc}")

    def _engine_or_refused(self, ask):
        """`ask(engine)`'s future, or one already failed when Claude is not
        running. Through self.engine at call time: an update can replace the
        engine while the MCP dialog is open."""
        return ask(self.engine) if self.engine else refused()

    def _show_mcp(self, report):
        self._mcp_asked = False
        ask = self._engine_or_refused
        dlg = McpDialog(
            self, report,
            ask_status=lambda: ask(lambda e: e.request_mcp_status()),
            toggle=lambda name, on: ask(lambda e: e.toggle_mcp_server(name, on)),
            reconnect=lambda name: ask(lambda e: e.reconnect_mcp_server(name)),
            add=lambda name, args: self._change_mcp_config(
                "add", name, args),
            remove=lambda name, scope: self._change_mcp_config(
                "remove", name, mcp_config.remove_args(name, scope)),
            removed=lambda: self._mcp_removed,
            sign_in=lambda name: ask(lambda e: e.sign_in_mcp_server(name)))
        self._mcp_dialog = dlg
        try:
            dlg.ShowModal()
        finally:
            self._mcp_dialog = None
            dlg.Destroy()
        self.transcript.focus_input()

    def _change_mcp_config(self, action, name, args):
        """Run `claude mcp add` or `remove` off the GUI thread, since it
        shells out. Returns a future that fails with mcp_config.ChangeFailed;
        an add's is answered with the future of switching the server on by
        name, which is what brings a server the running session has not read
        into it (see mcp_config). Carried through even if the dialog has
        closed, which is then told nothing, so a failure is said here."""
        changed = concurrent.futures.Future()
        cwd = self.cwd

        def finished(error):
            if error:
                if not self._mcp_dialog:
                    self.notify(mcp_servers.outcome(action, name, error=error))
                changed.set_exception(mcp_config.ChangeFailed(error))
            elif action == "add":
                self._mcp_removed.discard(name)
                changed.set_result(self._engine_or_refused(
                    lambda e: e.toggle_mcp_server(name, True, just_added=True)))
            else:
                self._mcp_removed.add(name)
                changed.set_result(None)

        run_off_ui(lambda: mcp_config.run(args, cwd), finished,
                   lambda exc: finished(str(exc) or type(exc).__name__),
                   owner=self, name="mcp-config")
        return changed

    def _show_task_output(self, name, answer):
        # The name is in the title, which is read as the dialog opens; the
        # heading is not.
        dlg = TextDialog(self._tasks_dialog or self, f"Output of {name}",
                         f"Output of {name}", "&Output:",
                         tasks.plain_output(answer), (700, 500),
                         wrap=False)
        try:
            dlg.ShowModal()
        finally:
            dlg.Destroy()

    # ---- attaching files ---------------------------------------------------

    def _on_attach(self, _event=None):
        wx.CallAfter(self._choose_attachments)

    def _choose_attachments(self):
        dlg = AttachDialog(self, self.cwd, self._suggest_files)
        try:
            if dlg.ShowModal() != wx.ID_OK:
                return
            paths = dlg.chosen
        finally:
            dlg.Destroy()
        self.transcript.set_draft(
            attach.appended(self.transcript.draft(), paths, self.cwd))
        self.transcript.focus_input()
        self.transcript.announce(attach.spoken(paths))

    def _suggest_files(self, query):
        if self.engine:
            return self.engine.suggest_files(query)
        return refused()

    # ---- rewinding: the conversation, Claude's file changes, or both ------

    def _rewind_refusal(self):
        """Why a rewind cannot run now, or None. Never during a turn: Claude
        could be part way through editing the same files."""
        if not self.engine:
            return "Claude is not running."
        if self.engine.is_busy():
            return "Claude is working. Stop it or let it finish, then rewind."
        if self.history.loading:
            return "The conversation is still loading."
        if self.updates.paused:
            return PAUSED_FOR_UPDATE
        return None

    def _on_rewind(self, _event=None):
        wx.CallAfter(self._choose_rewind)

    def _choose_rewind(self):
        refusal = self._rewind_refusal()
        if refusal is None and not len(self.checkpoints):
            refusal = "There are no messages in this conversation to go back to."
        if refusal:
            self._say(refusal)
            return
        dlg = RewindDialog(self, self.checkpoints.newest_first())
        try:
            chosen = dlg.chosen if dlg.ShowModal() == wx.ID_OK else None
        finally:
            dlg.Destroy()
        if not chosen:
            return
        uuid = chosen[0]
        prompt = self.checkpoints.text_of(uuid)
        self.set_status("Checking what would change")

        def checked(answer, error):
            self.show_state()
            # A dry run that fails still leaves the conversation to rewind.
            self._confirm_rewind(uuid, prompt, answer, error)

        self._rewind_files(uuid, True, checked)

    def _rewind_files(self, uuid, dry_run, answered):
        """Ask the engine to rewind the files to `uuid`, then
        `answered(answer, error)` on the GUI thread: the CLI's dict, empty on
        failure, and the failure's sentence or None."""
        when_answered(self.engine.rewind_files(uuid, dry_run),
                      lambda answer: answered(answer or {}, None),
                      lambda exc: answered({}, str(exc)), owner=self)

    def _confirm_rewind(self, uuid, prompt, answer, error):
        body, files = rewind.confirmation(
            prompt, answer, self.cwd, error,
            commands=self.checkpoints.commands_since(uuid))
        dlg = RewindConfirmDialog(self, body, files)
        try:
            action = dlg.action if dlg.ShowModal() == wx.ID_OK else None
        finally:
            dlg.Destroy()
        if not action:
            return
        refusal = self._rewind_refusal()
        if refusal:
            self._say(refusal)
            return
        if action == rewind.CONVERSATION:
            self._rewind_conversation(uuid, prompt)
            return
        # Files first, so a failure leaves the conversation as it is.
        then_conversation = action == rewind.BOTH
        self.set_status("Undoing file changes")
        self._rewind_files(uuid, False, lambda answer, error: self._files_rewound(
            uuid, prompt, then_conversation, answer, error))

    def _files_rewound(self, uuid, prompt, then_conversation, answer, error):
        if not error and not answer.get("canRewind"):
            error = answer.get("error") or "Claude Code cannot undo them from there."
        if error:
            sounds.play("error")
            self.show_state()
            untouched = (" The conversation was not rewound either."
                         if then_conversation else "")
            self.notify(f"Could not undo Claude's file changes. {error}{untouched}")
            return
        if then_conversation:
            self._rewind_conversation(uuid, prompt, rewind.done(prompt, answer))
            return
        self.show_state()
        self.notify(rewind.done(prompt, answer))

    def _rewind_conversation(self, uuid, prompt, files_done=""):
        """Reads the saved conversation off the GUI thread for the message
        before `uuid`, which is where it is cut."""
        session_id, cwd = self.session_id, self.cwd
        if not session_id:
            self._rewind_failed(files_done, "The conversation has not been saved yet.")
            return
        self.set_status("Rewinding the conversation")

        def answer(messages, error=None):
            self._finish_conversation_rewind(session_id, uuid, prompt,
                                             files_done, messages, error)

        run_off_ui(lambda: get_session_messages(session_id, directory=cwd),
                   answer,
                   lambda exc: answer(None, str(exc) or type(exc).__name__),
                   owner=self, name="rewind-read")

    def _finish_conversation_rewind(self, session_id, uuid, prompt, files_done,
                                    messages, error):
        kept = None if error else before(messages, uuid)
        if kept is None:
            self._rewind_failed(files_done, error or "That message is not in "
                                "the saved conversation.")
            return
        refusal = self._rewind_refusal()
        if refusal or session_id != self.session_id:
            self.show_state()
            self._say(refusal or "The conversation changed, so it was not rewound.")
            return
        # Ahead of the restart, whose focus move puts the caret at the end.
        # Anything already typed is kept, after the message.
        typed = self.transcript.draft().strip()
        self.transcript.set_draft(prompt + ("\n\n" + typed if typed else ""))
        ending = " ".join(filter(None, [files_done,
                                        rewind.rewound(prompt, fresh=not kept)]))
        if kept:
            self.restart_engine(resume=session_id, resume_at=kept[-1].uuid,
                                messages=kept, ending=ending)
        else:
            self.restart_engine(lead=ending)

    def _rewind_failed(self, files_done, reason):
        sounds.play("error")
        self.show_state()
        self.notify(" ".join(filter(None, [
            files_done, f"Could not rewind the conversation. {reason}"])))

    def _report_shim_unresolved(self, shim_path):
        """The claude on PATH is a wrapper script and resolve_cli_exe could not
        find the real executable. Deliberately NOT an offer to install: Claude
        Code is present, and pushing a second copy on someone with a working
        install is the wrong default. Normal npm installs never get here:
        the npm package is found beside the script, or `claude doctor` names
        the real path."""
        # The failed engine still owns a background loop.
        self.drop_engine()
        if self._shim_fix_offered:
            return
        self._shim_fix_offered = True
        self.notify(
            f"Claude Code is installed on this {COMPUTER}, but Claudio could not find "
            "the actual program file to talk to.\n\n"
            "What is on the system path is a small wrapper script:\n"
            f"    {shim_path}\n\n"
            "One-off commands work through that wrapper, which is why signing "
            "in succeeded, but a live conversation cannot pass through it.\n\n"
            "Running 'claude doctor' in a terminal will show where Claude Code "
            "really lives. If it reports no path, reinstalling Claude Code from "
            "https://claude.ai/install.ps1 will fix it for good, and your "
            "existing copy can stay where it is.",
            "Cannot reach Claude Code",
        )
        self.transcript.focus_input()

    def _offer_config_free_restart(self):
        """Claude launched but never finished starting: offer a restart without
        the user's own configuration, the usual cure when a configured MCP
        server will not start. A modal, because what is given up (CLAUDE.md,
        MCP servers, custom commands) has to be stated before they agree."""
        if self._config_offer_made:
            return
        self._config_offer_made = True
        dlg = wx.MessageDialog(
            self,
            "Claude started but never finished loading, so Claudio stopped "
            "waiting for it.\n\n"
            "This is usually one of your configured MCP servers failing to "
            "start up.\n\n"
            "Shall I try again without your own Claude configuration? Claude "
            "will work normally, but for this session it will skip your "
            "CLAUDE.md instructions, your MCP servers, and any custom "
            "commands you have added.",
            "Claude did not finish starting",
            wx.YES_NO | wx.ICON_QUESTION,
        )
        dlg.SetYesNoLabels("&Try without my configuration", "&Cancel")
        try:
            go = dlg.ShowModal() == wx.ID_YES
        finally:
            dlg.Destroy()
        if go:
            self.restart_engine(skip_user_config=True)
        else:
            self.transcript.focus_input()

    def _on_turn_complete(self, result: ev.TurnResult):
        self.set_status("Ready")
        if self.usage.take_result(result):
            return
        # Unsolicited: no user turn was waiting (a background task finished).
        # Its messages were already shown and spoken, and focus must NOT move
        # under somebody reading or typing.
        if not result.solicited:
            return
        if self.voice and self.voice.on_turn_complete(result, self._got_reply):
            return
        reason = result.reason
        problem = turn_end.explain(reason, result.is_error, result.api_status)
        if problem:
            # Spoken whatever Speak responses says: the turn may have died
            # mid-reply with nothing else to show it.
            sounds.play("error")
            details = "; ".join(result.errors)
            self.append("System", problem + (f" Details: {details}" if details else ""))
            self.transcript.announce(problem)
            self.set_status(WIDEST_STATE)
            return
        if reason in turn_end.STOPPED:
            # Whatever came before it: thinking and tool calls count as a
            # reply, and under Responses only neither is spoken, so a Stop
            # pressed before the answer was otherwise met with silence.
            self.transcript.announce("Stopped.")
            return
        if not self._got_reply:
            # Nothing at all to see or hear, which is what a silent slash
            # command looks like. A cue and a line, so it is not a black hole.
            sounds.play("reply")
            if self._speak_responses:
                self.transcript.announce("Done. Nothing to show for that.")
            return
        if self._speak_responses:
            # Already spoken message by message; focus stays in the box.
            return
        # Speech off: one arrival cue, and focus to the reply to read on demand.
        sounds.play("reply")
        self.transcript.focus_response()

    # ---- shared helpers --------------------------------------------------

    def _say(self, msg):
        """Speak a confirmation. Never written to the status field, which
        holds the state: see `show_state`."""
        self.transcript.announce(msg)

    def show_welcome(self, lead=""):
        """`lead` is written as its own line above the welcome and spoken at
        the start of it, so it is heard first, when the engine is ready."""
        msg = self._welcome_text()
        if lead:
            self.append(app_updates.SPEAKER, lead)
        self.append("System", msg)
        self._welcome_msg = msg
        # Apart from the welcome, which the models event re-words.
        self._welcome_lead = lead

    def _welcome_text(self):
        project_name = os.path.basename(self.cwd) or self.cwd
        model_name = self.models.display_model_name()
        effort = self.models.effort_phrase()
        if effort:
            model_name = f"{model_name}, {effort}"
        mode = mode_name(self.models.mode)
        if self._mode_refused_at_start:
            mode += (f". Claude Code would not start in "
                     f"{mode_name(self._mode_refused_at_start)} here")

        # Not in a real project: the window sits in the projects root or home.
        projects_root = settings.PROJECTS_ROOT.get()
        is_no_project = (same_folder(self.cwd, projects_root)
                         or same_folder(self.cwd, os.path.expanduser("~")))
        if self.voice:
            if settings.ASSISTANT.get():
                press = voice_keys.saved().press()
                reach = (f"To talk to it from anywhere, {press} and start "
                         "with Hey Claudio, or type here. ")
            else:
                reach = "It is here for anything outside a project. "
            msg = (
                f"This is the Claudio Assistant. {reach}"
                "Its standing instructions are the CLAUDE.md file in "
                f"{self.cwd}. "
                f"Model: {model_name}. Permission mode: {mode}."
            )
        elif is_no_project:
            here = os.path.normpath(self.cwd)
            folder_name = os.path.basename(here) or here
            msg = (
                f"Claudio is not in a specific project yet. "
                f"You are currently in {folder_name}. "
                f"To open a project, {open_menu('Projects', 'P')}. "
                "The project you choose will open here in this window, "
                "unless you have started a conversation here. "
                "After that, each project you open will launch in its own new window. "
                f"To create a new project, press {SHORTCUT_KEY} Shift N. "
                f"Model: {model_name}. Permission mode: {mode}."
            )
        else:
            msg = (
                f"You are working on the {project_name} project. "
                f"Model: {model_name}. Permission mode: {mode}. "
                f"To continue a previous conversation here, press {SHORTCUT_KEY} Shift C. "
                "What would you like to do?"
            )
        notice = self._voice_input_notice()
        if notice:
            msg += " " + notice
        if self.remote.ended_notice:
            msg = self.remote.ended_notice + " " + msg
        return msg

    def _voice_input_notice(self):
        """The one line that says the voice key exists, added to the first
        welcome after voice input arrives and never again.

        First-run setup offers voice input and names the key. An install set
        up without that offer has voice input on by default, so nothing but
        this line mentions the key to it. Not in the launcher's welcome, which
        is hidden and would spend the one telling on nobody, and not in the
        assistant's when the assistant is on, since that welcome names the key
        itself.

        Decided once per window and recorded as told only when spoken
        (`speak_held_welcome`): a held welcome is worded again when the
        confirmed model arrives, and deciding afresh then would find the
        telling already spent and drop the line."""
        if self._voice_notice is not None:
            return self._voice_notice
        self._voice_notice = ""
        saved = settings.read_all()
        if self.launcher or not settings.VOICE_INPUT.get(saved):
            return ""
        if self.voice and settings.ASSISTANT.get(saved):
            return ""
        if settings.VOICE_INPUT_TOLD.get(saved):
            return ""
        key = voice_keys.saved(all_saved=saved)
        self._voice_notice = (
            f"You can speak to this window instead of typing: "
            f"{key.press()} and speak your message to Claudio. To send it, "
            f"stop talking for a few seconds, or {key.press()} again.")
        return self._voice_notice

    def speak_held_welcome(self, focus):
        if not self._welcome_msg:
            return
        if focus:
            self.transcript.focus_input()
        lead = self._welcome_lead
        self.transcript.announce(
            f"{lead} {self._welcome_msg}" if lead else self._welcome_msg)
        self._welcome_msg = None
        self._welcome_lead = ""
        self._mode_refused_at_start = None
        self.remote.ended_notice = ""
        if self._voice_notice:
            self._voice_notice = ""
            settings.VOICE_INPUT_TOLD.save(True)

    def append(self, speaker, text):
        """Add a message. Returns its body as it is to be spoken."""
        return self.transcript.append(speaker, text)

    def notify(self, text, speaker="System"):
        """Write to the conversation and speak it, so it is heard wherever
        focus is in the window."""
        self.append(speaker, text)
        self.transcript.announce(text)

    def links_problems(self, problems):
        """`folder_links` reporting from its worker thread."""
        wx.CallAfter(self.notify, " ".join(problems))

    def alert(self, text, title):
        """notify, and when this is a background window sitting hidden, a
        system notification as well, since a hidden window raises no
        speech."""
        self.notify(text, title)
        if self.background and not self.IsShown():
            self.background.notify(title, text)

    def set_status(self, text):
        """Write the state field. For a state, or a step in progress such as
        "Starting Claude..."; a confirmation is spoken through `_say`
        instead, or it stays in the field after the moment has passed."""
        self._status_text = text
        sb = self.GetStatusBar()
        if sb:
            sb.SetStatusText(
                text + (LISTENING_STATUS if self._listening else ""),
                _SB_STATUS)

    def show_listening(self, on):
        """The listen lock is talking to this window, or has stopped:
        the message box's tint and the state field follow it."""
        if on == self._listening:
            return
        self._listening = on
        self.transcript.set_listening(on)
        self.set_status(self._status_text)

    def show_state(self):
        """Put the state field back to Ready or Working once a step in
        progress is over."""
        busy = self.engine is not None and self.engine.is_busy()
        self.set_status("Working" if busy else "Ready")

    def show_elapsed(self, seconds):
        """How long the current wait has been running, in its own field.
        `None` clears it.

        CALLED EVERY SECOND, WRITTEN EVERY ELAPSED_EVERY. The cadence lives
        here rather than in the two tickers that call it, so neither can
        write the field faster than it is meant to be written."""
        bucket = None if seconds is None else int(seconds) // ELAPSED_EVERY
        if bucket == self._elapsed_bucket:
            return
        self._elapsed_bucket = bucket
        sb = self.GetStatusBar()
        if sb:
            sb.SetStatusText(_elapsed_text(bucket), _SB_ELAPSED)

    def refresh_status_fields(self):
        sb = self.GetStatusBar()
        if not sb:
            return
        sb.SetStatusText(self.models.mode_field_text(), _SB_MODE)
        sb.SetStatusText(self.usage.status_text(), _SB_USAGE)
        sb.SetStatusText(self.models.model_field_text(), _SB_MODEL)

    def _on_read_status(self, _event=None):
        """Speak the whole status bar.

        A route that depends on no hit test, unlike a screen reader's own
        status bar key, so it reaches the bar whatever the window is doing.

        READ BACK OFF THE FIELDS rather than rebuilt from the values behind
        them, so what is spoken cannot drift from what is shown."""
        sb = self.GetStatusBar()
        if not sb:
            return
        fields = [sb.GetStatusText(i).strip() for i in range(sb.GetFieldsCount())]
        # A full stop between fields: a screen reader runs comma separated
        # clauses together, and these are separate facts rather than a list.
        spoken = ". ".join(f for f in fields if f)
        self.transcript.announce(f"{spoken}." if spoken else "The status bar is empty.")

    def refresh_title(self):
        folder_name = os.path.basename(os.path.normpath(self.cwd)) or self.cwd
        claim = self._claim
        self.SetTitle(chrome.window_title(
            folder_name,
            number=claim.number if claim else 1,
            parent=chrome.parent_name(self.cwd) if claim and claim.clash
            else None,
            launcher=self.launcher, assistant=self.voice,
            remote=bool(self.remote.active),
            path=self.cwd if self._show_path_in_title else None))

    # ---- folder locking --------------------------------------------------

    def _claim_folder(self, folder):
        """True if this window may use the folder: it got the lock, or the user
        chose to open anyway. A refusal leaves the current lock alone."""
        claim = claim_folder(folder, replacing=self._claim)
        if claim is None:
            if not self._ask_open_anyway(folder, FolderLock(folder).holder_pid()):
                return False
            claim = claim_another_window(folder, replacing=self._claim)
        self._swap_claim(claim)
        return True

    def _swap_claim(self, claim):
        if self._claim:
            self._claim.release()
        self._claim = claim

    def _ask_open_anyway(self, folder, pid):
        who = f" (in process {pid})" if pid else ""
        # A new window asks before it is shown, and the user may have gone on
        # typing where they opened it: behind that window, the question
        # reads as a project that never opened.
        launcher.claim_foreground()
        dlg = wx.MessageDialog(
            self,
            f"The folder\n\n{folder}\n\nis already open in another window{who}.\n\n"
            "Opening it here as well means two separate conversations on the "
            "same project, which can get confusing and edits may clash.\n\n"
            "Open it anyway?",
            "Folder already open",
            wx.YES_NO | wx.NO_DEFAULT | wx.ICON_WARNING,
        )
        # NO ACCESS KEYS. A message box takes a button's letter without Alt, so
        # a letter typed as the question arrives would answer it.
        dlg.SetYesNoLabels("Open anyway", "Cancel")
        try:
            anyway = dlg.ShowModal() == wx.ID_YES
        finally:
            dlg.Destroy()
        log(f"folder guard: {folder} is held by process {pid}; process "
            f"{os.getpid()} was "
            f"{'opened anyway' if anyway else 'cancelled'}")
        return anyway

    # ---- menus -----------------------------------------------------------

    def _on_menu_open(self, event):
        if event.GetMenu() == self.projects.menu:
            self.projects.repopulate()
        self._remote_control_item.Check(self.remote.active)
        event.Skip()

    # ---- copy code -------------------------------------------------------

    def _on_copy_code(self, _event=None):
        # The transcript holds the parsed code; the answer arrives at
        # _on_code_list.
        self.transcript.request_code_list()

    def _on_code_list(self, items, here=False):
        """Every code span in the most recent reply that had any, or with
        `here` in the message at the transcript's caret. A single one is
        copied at once: a choice of one only has one right answer."""
        if not items:
            msg = ("No code or commands in this message." if here
                   else "No code or commands in Claude's recent replies.")
            self._say(msg)
            return
        if len(items) == 1:
            self._copy_code_to_clipboard(items[0].get("text", ""),
                                         bool(items[0].get("block")))
            return
        dlg = CopyCodeDialog(self, items, here)
        try:
            if dlg.ShowModal() == wx.ID_OK and dlg.selected_text:
                self._copy_code_to_clipboard(dlg.selected_text, True)
        finally:
            dlg.Destroy()

    def _copy_code_to_clipboard(self, text, is_block):
        """The one clipboard path, for code copied from the conversation and
        from the Copy code picker alike."""
        if not text:
            return
        if not copy_to_clipboard(text):
            self._say("Could not open the clipboard. Try again.")
            return
        lines = text.count("\n") + 1
        if is_block and lines > 1:
            msg = f"Copied {lines} lines of code."
        else:
            # Short enough to speak back, which confirms WHICH command was
            # copied when a reply offered several.
            one = text.strip()
            msg = (f"Copied: {one}" if len(one) <= 80
                   else f"Copied {len(one)} characters.")
        # No cue: the only fitting one is "reply", which would announce a
        # reply that never came.
        self._say(msg)

    # ---- conversations ---------------------------------------------------

    def conversation_in_progress(self):
        """Something a restart of the engine would throw away."""
        busy = bool(self.engine and self.engine.is_busy())
        return bool(self._has_conversation or busy or self._send_queue)

    def _on_new_conversation(self, _event=None):
        """Ctrl+N and the menu confirm first, since one stray key would clear
        the chat; typed /clear does not, since typing it is deliberate."""
        if self._refused_while_paused():
            return
        busy = bool(self.engine and self.engine.is_busy())
        if self.conversation_in_progress():
            text = ("Claude is still working. Stop and start a new conversation?"
                    if busy else "Start a new conversation?")
            if self.remote.active:
                # The next engine reattaches (RemoteControl.on_ready).
                text += ("\n\nRemote Control stays on. On your phone, the new "
                         "conversation continues in the same entry, after "
                         "the earlier messages.")
            if not self._may_leave(text, "New conversation", "&Start new",
                                   busy):
                return
        self.new_conversation()

    def _may_leave(self, question, title, yes, busy):
        """Ask before this conversation gives way to another. On No, focus
        goes back to the message box."""
        dlg = wx.MessageDialog(
            self,
            question + "\n\nThis one stays saved and can be resumed from the "
            "Sessions menu.",
            title,
            # Enter must not stop a reply under way.
            wx.YES_NO | wx.ICON_QUESTION | (wx.NO_DEFAULT if busy else 0),
        )
        dlg.SetYesNoLabels(yes, "&Cancel")
        try:
            confirmed = dlg.ShowModal() == wx.ID_YES
        finally:
            dlg.Destroy()
        if not confirmed:
            self.transcript.focus_input()
        return confirmed

    def _may_resume(self, title):
        """Ask before resuming another conversation ends a reply under way,
        since one stray key would do it. With Claude idle nothing is lost, so
        nothing is asked."""
        if not (self.engine and self.engine.is_busy()):
            return True
        return self._may_leave(
            "Claude is still working. Stop and open the other conversation?",
            title, "&Stop and open", busy=True)

    def new_conversation(self):
        """A fresh session in the same folder, which clears context as /clear
        does in the terminal. The old one stays on disk and can be resumed."""
        if self._refused_while_paused():
            return
        self._send_queue = []
        if not self.engine:
            # Nothing running (Claude Code not installed yet): nothing to reset.
            self.transcript.clear()
            self.show_welcome()
            self.transcript.focus_input()
            return
        self.restart_engine()

    def _refused_while_paused(self):
        """True, with the reason said, while Claude is paused for an update.
        The update's end brings back the conversation it paused, so one
        started meanwhile would be on screen only."""
        if not self.updates.paused:
            return False
        self.notify(PAUSED_FOR_UPDATE)
        return True

    def _on_continue_last(self, _event=None):
        resume_trace.begin("continue last conversation")
        sessions = self._list_sessions("Continue last conversation")
        resume_trace.mark(f"{len(sessions)} sessions listed")
        if sessions and self._may_resume("Continue last conversation"):
            self.restart_engine(resume=sessions[0].session_id)

    def _on_resume_pick(self, _event=None):
        resume_trace.begin("resume a conversation")
        sessions = self._list_sessions("Resume a conversation")
        resume_trace.mark(f"{len(sessions)} sessions listed")
        if not sessions:
            return
        dlg = SessionDialog(self, sessions)
        try:
            if dlg.ShowModal() == wx.ID_OK:
                info = dlg.get_selected()
                if info and self._may_resume("Resume a conversation"):
                    # The clock restarts at the choice: the time before it is
                    # the user reading the list, which is theirs to spend.
                    resume_trace.begin("resume a conversation, chosen")
                    self.restart_engine(resume=info.session_id)
        finally:
            dlg.Destroy()
            self.transcript.focus_input()

    def _list_sessions(self, title):
        """This folder's recent sessions, or [] after telling the user."""
        try:
            sessions = list_recent_sessions(self.cwd, limit=50)
        except Exception as exc:  # noqa: BLE001 - the user is told, whatever the SDK raised
            wx.MessageBox(f"Could not list previous conversations: {exc}",
                          title, wx.OK | wx.ICON_ERROR, self)
            return []
        if not sessions:
            wx.MessageBox("There are no previous conversations in this folder yet.",
                          title, wx.OK | wx.ICON_INFORMATION, self)
        return sessions

    def restart_engine(self, cwd=None, resume=None, skip_user_config=False,
                       lead="", resume_at=None, messages=None, ending=None):
        """`lead`: a sentence written first and heard before anything else
        the restart says (`show_welcome`, `HistoryLoad.start`). `resume_at`
        cuts the resumed conversation after that message, as a rewind does;
        `messages` and `ending` go to `HistoryLoad.start`."""
        if self._refused_while_paused():
            return
        changing_folder = (
            cwd is not None and not same_folder(cwd, self.cwd)
        )
        if cwd is None:
            cwd = self.cwd
        if changing_folder and not self._claim_folder(cwd):
            return
        if resume:
            self.set_status("Resuming...")
        elif changing_folder:
            self.set_status("Restarting in new folder...")
        else:
            self.set_status("Starting a new conversation...")

        # A restart on the same conversation (a rewind) keeps what was
        # allowed for it.
        kept = (self.engine.tools_allowed_always
                if self.engine and resume and resume == self.session_id
                else ())
        if self.engine:
            self.drop_engine()
            resume_trace.mark("old engine shut down")
        # A welcome held for the engine just dropped is not said over what
        # comes next.
        self._welcome_msg = None
        self._welcome_lead = ""
        self._mode_refused_at_start = None
        self.cwd = cwd
        self.refresh_title()

        self.history.abandon()
        self.transcript.clear()
        resume_trace.mark("conversation cleared")
        # A resumed conversation's prompts come back with its history.
        self.checkpoints.clear()
        self._got_reply = False
        self._has_conversation = bool(resume)
        # The CLI reports the id only in the init event of the first turn, so
        # without this a resumed conversation reads as none until a message is
        # sent, and a new one still carries the previous conversation's id.
        self.session_id = resume
        # Before the welcome, which carries its notice.
        self.remote.on_engine_replaced(same_folder=not changing_folder)
        if resume:
            if lead:
                self.append(app_updates.SPEAKER, lead)
            if self.remote.ended_notice:
                self.append("Remote Control", self.remote.ended_notice)
            self.append("System", "Loading your previous conversation, please wait...")
        else:
            self.show_welcome(lead=lead)
        if skip_user_config:
            self.append(
                "System",
                "Starting Claude without your own configuration. Your "
                "CLAUDE.md instructions, MCP servers and custom commands are "
                "skipped for this session. Start a new conversation to go back "
                "to your normal setup.",
            )

        self.build_engine(resume=resume, skip_user_config=skip_user_config,
                          resume_at=resume_at, allowed_always=kept)
        resume_trace.mark("new engine started")
        self.models.sync()
        resume_trace.mark("models synced")
        if resume:
            self.history.start(resume, preface=self.remote.ended_notice,
                               lead=lead, messages=messages, ending=ending)
            self.remote.ended_notice = ""
        self.transcript.focus_input()
        resume_trace.mark("focus in the message box")

    # ---- app settings and the quick toggles ------------------------------
    #
    # App settings and the Ctrl+Shift+S / F shortcuts put a change into effect
    # through the same _apply_* helpers, so it behaves the same whichever
    # route is taken. Saving is the caller's: App settings saves the whole
    # dialog in one write, a shortcut saves its one setting.

    def _apply_speak(self, on):
        self._speak_responses = bool(on)

    def _apply_detail(self, detail):
        self._detail = chat_detail.detail_level(detail)
        self.transcript.set_detail(self._detail)

    def _apply_show_thinking(self, on):
        self._show_thinking = bool(on)
        self.transcript.set_show_thinking(self._show_thinking)

    def _apply_show_path_in_title(self, on):
        self._show_path_in_title = bool(on)
        self.refresh_title()

    def _apply_show_status_bar(self, on):
        """Hidden, the bar is still written, so the status report reads it
        as before. It draws nothing, so a reader that echoes text as it is
        drawn (JAWS with Screen Echo on All) has nothing to read."""
        self._show_status_bar = bool(on)
        sb = self.GetStatusBar()
        if sb and sb.IsShown() != self._show_status_bar:
            sb.Show(self._show_status_bar)
            # The frame gives the bar's height to the body only on a resize.
            self.SendSizeEvent()

    def _apply_stream_log(self, on):
        if bool(on) == self._stream_log.enabled:
            return
        self._stream_log.set_enabled(bool(on))
        if on:
            # The path goes in the transcript, where it can be copied, rather
            # than read aloud. It is a System line, which responses-only hides,
            # so the new state is announced as well.
            self.append("System",
                        f"Message stream logging is ON. Log file: {self._stream_log.path}")
            self.transcript.announce(
                "Message stream logging is on. The log is in "
                f"{paths.LOGS_PLACE}.")
        else:
            self.transcript.announce("Message stream logging is off.")

    def _apply_focus_log(self, on):
        if bool(on) == self._focus_log.enabled:
            return
        self._focus_log.set_enabled(bool(on))
        self.transcript.set_focus_reporter(self._focus_log.event if on else None)
        if on:
            self.append("System",
                        f"Focus logging is ON. Log file: {self._focus_log.path}")
            self.transcript.announce(
                f"Focus logging is on. The log is in {paths.LOGS_PLACE}.")
        else:
            self.transcript.announce("Focus logging is off.")

    # EVERY TOGGLE ANNOUNCES ITS NEW STATE, and OFF is the direction that
    # matters: turned off silently, the app sounds broken. A change to the
    # status bar is never announced. An announcement is not gated on Speak
    # responses, so the off state can always be spoken.

    def _on_cycle_detail(self, _event=None):
        levels = chat_detail.DETAIL_LEVELS
        self._apply_detail(levels[(levels.index(self._detail) + 1) % len(levels)])
        settings.TOOL_DETAIL.save(self._detail)
        self.transcript.announce(DETAIL_ANNOUNCED[self._detail])

    def _on_toggle_speak(self, _event=None):
        self._apply_speak(not self._speak_responses)
        settings.SPEAK_RESPONSES.save(self._speak_responses)
        self.transcript.announce(
            "Speaking responses is on." if self._speak_responses
            else f"Speaking responses is off. Press {SHORTCUT_KEY} Shift S to "
                 "turn it back on."
        )

    def _on_toggle_sound(self, _event=None):
        enabled = not sounds.is_enabled()
        sounds.set_enabled(enabled)
        if enabled:
            sounds.play("reply")  # a sample of what was turned on
        self.transcript.announce("Sound cues are on." if enabled
                                 else "Sound cues are off.")

    def _on_activate_app(self, event):
        self.in_front = event.GetActive()
        if event.GetActive() and chrome.behind_a_modal(self):
            wx.CallAfter(chrome.forward_to_modal, self)
        elif event.GetActive():
            if not self._activated_once:
                # A new window starts in the message box, where wx would put
                # focus on the transcript, the first control. ONCE only, so
                # returning from another app keeps the user's place in the
                # transcript.
                self._activated_once = True
                wx.CallAfter(self.transcript.focus_input)
            # Back in front, including from a dialog of its own closing: an
            # update question that was waiting for that asks now, and any
            # offer waits for it to close. Deferred until the focus has
            # settled in the window, or the dialog's text is never read.
            if not self.app_updates.ask_waiting():
                wx.CallAfter(self.offer_reader_audio)
        event.Skip()

    def _on_app_settings(self, _event=None):
        cue_states = [(key, label, sounds.is_cue_enabled(key))
                      for key, label in sounds.CUES_IN_ORDER]
        saved = settings.read_all()
        dlg = SettingsDialog(
            self,
            sound_enabled=sounds.is_enabled(),
            background_mode=sounds.background_mode(),
            speak_responses=self._speak_responses,
            detail=self._detail,
            show_thinking=self._show_thinking,
            stream_log=self._stream_log.enabled,
            focus_log=self._focus_log.enabled,
            voice_text_log=settings.VOICE_TEXT_LOG.get(saved),
            cue_states=cue_states,
            thinking_style=sounds.thinking_style(),
            thinking_styles=sounds.THINKING_STYLES,
            on_preview_thinking=sounds.preview_thinking,
            show_path_in_title=self._show_path_in_title,
            show_status_bar=self._show_status_bar,
            speak_sent=settings.SPEAK_SENT.get(saved),
            theme=self._theme_choice,
            **_drive_settings(self.drive if features.SELF_DRIVE else None, saved),
            projects_root=project_tools.projects_root(),
            launcher_on=settings.PROJECT_LAUNCHER.get(saved),
            pc_name=settings.PC_NAME.get(saved),
            assistant_on=settings.ASSISTANT.get(saved),
            voice_input=settings.VOICE_INPUT.get(saved),
            voice_model=settings.VOICE_MODEL.get(saved),
            assistant_voice=settings.ASSISTANT_VOICE.get(saved),
            assistant_rate=settings.ASSISTANT_RATE.get(saved),
            assistant_fresh_after=settings.ASSISTANT_FRESH_AFTER.get(saved),
            voice_key=voice_keys.saved(all_saved=saved),
            lock_key=voice_keys.saved(voice_keys.LOCK, saved),
            lock_quiet_after=settings.LOCK_QUIET_AFTER.get(saved),
            lock_idle=settings.LOCK_IDLE.get(saved),
            lock_explain=settings.LOCK_EXPLAIN.get(saved),
            mic_quiet_after=settings.MIC_QUIET_AFTER.get(saved),
            mic_wait_for_speech=settings.MIC_WAIT_FOR_SPEECH.get(saved),
            update_at_start=app_updates.checks_at_start(saved),
            update_last_checked=app_updates.last_checked_date(),
            update_skipped=settings.APP_UPDATE_SKIPPED.get(saved),
            reader_switches=[(setting, label, setting.get(saved))
                             for setting, label
                             in native_transcript.READER_SWITCHES],
        )
        try:
            if dlg.ShowModal() == wx.ID_OK:
                self._save_app_settings(dlg)
        finally:
            dlg.Destroy()

    def _save_app_settings(self, dlg):
        """Save the whole dialog in one write, so a failure part way can never
        leave half of it saved, then put each change into effect. The cues
        need nothing more: `sounds` follows the file, so no `sounds` setter is
        called."""
        # Read by the background Claudio when it builds its voice, so it is
        # told to rebuild when one of these changes.
        voice = {
            settings.VOICE_MODEL: dlg.voice_model,
            settings.ASSISTANT_VOICE: dlg.assistant_voice,
            settings.ASSISTANT_RATE: dlg.assistant_rate,
            settings.MIC_QUIET_AFTER: dlg.mic_quiet_after,
            settings.MIC_WAIT_FOR_SPEECH: dlg.mic_wait_for_speech,
            settings.LOCK_QUIET_AFTER: dlg.lock_quiet_after,
            settings.LOCK_IDLE: dlg.lock_idle,
        }
        saved = settings.read_all()
        # The keys are compared as keys: three settings never saved still
        # read as the default key, which is no change.
        voice_changed = (
            any(setting.get(saved) != value
                for setting, value in voice.items())
            or voice_keys.saved(all_saved=saved) != dlg.voice_key
            or voice_keys.saved(voice_keys.LOCK, saved) != dlg.lock_key)
        voice |= voice_keys.as_settings(dlg.voice_key)
        voice |= voice_keys.as_settings(dlg.lock_key, voice_keys.LOCK)
        setup = feature_switches.set_up_voice(
            self, dlg.assistant_on, dlg.voice_input, dlg.assistant_voice,
            dlg.voice_model, dlg.voice_key)
        told = setup.told
        switches = feature_switches.change(dlg.launcher_on, dlg.assistant_on,
                                           dlg.voice_input, told)
        settings.save({
            settings.SOUND_CUES: dlg.sound_enabled,
            settings.BACKGROUND_AUDIO: dlg.background_mode,
            settings.CUE_ENABLED: dict(dlg.cue_states),
            settings.THINKING_STYLE: dlg.thinking_style,
            settings.SPEAK_RESPONSES: dlg.speak_responses,
            settings.TOOL_DETAIL: dlg.detail,
            settings.SHOW_THINKING: dlg.show_thinking,
            settings.SHOW_PATH_IN_TITLE: dlg.show_path_in_title,
            settings.SHOW_STATUS_BAR: dlg.show_status_bar,
            # Read at each send, so saving is enough.
            settings.SPEAK_SENT: dlg.speak_sent,
            settings.THEME: dlg.theme,
            settings.STREAM_LOG: dlg.stream_log,
            settings.FOCUS_LOG: dlg.focus_log,
            settings.VOICE_TEXT_LOG: dlg.voice_text_log,
            **_drive_changes(dlg),
            settings.APP_UPDATE_AT_START: dlg.update_at_start,
            settings.PC_NAME: dlg.pc_name,
            # Read by the transcript at each caret move, the assistant at
            # each request and the listener at each lock, so saving is enough.
            **dlg.reader_switches,
            settings.ASSISTANT_FRESH_AFTER: dlg.assistant_fresh_after,
            settings.LOCK_EXPLAIN: dlg.lock_explain,
            **voice,
            **(switches.changes if switches else {}),
        })

        self._apply_speak(dlg.speak_responses)
        self._apply_detail(dlg.detail)
        self._apply_show_thinking(dlg.show_thinking)
        if features.SELF_DRIVE:
            _apply_drive_settings(self.drive, dlg)
        self._apply_stream_log(dlg.stream_log)
        self._apply_focus_log(dlg.focus_log)
        self._apply_show_path_in_title(dlg.show_path_in_title)
        self._apply_show_status_bar(dlg.show_status_bar)
        if dlg.theme != self._theme_choice:
            self._apply_theme(dlg.theme)
        # The background Claudio is told at once, so a switch takes effect
        # without waiting for the next sign-in.
        if switches:
            feature_switches.bring_into_line(switches,
                                             self._background_report)
        elif voice_changed and (dlg.assistant_on or dlg.voice_input):
            background_switches.reload_running()
        # Last, once everything is saved: a running speaker takes up the
        # natural voice the moment its files are on disk.
        feature_switches.offer_natural_voice(
            self, dlg.assistant_on, dlg.assistant_voice, dlg.voice_model,
            setup)

    def _on_voice_assistant(self, _event=None):
        on = settings.ASSISTANT.get()
        asked, voice = background_dialog.ask_voice_assistant(
            self, on, feature_switches.voice_question())
        if not asked:
            return
        if not on and not settings.VOICE_INPUT.get():
            # Checked here as on Save in App settings. Only while nothing is
            # listening: once it is, the background Claudio holds the key and
            # the check would name Claudio itself as the other program.
            problem = voice_trigger.why_unavailable(voice_keys.saved())
            if problem:
                wx.MessageBox(problem, "Voice key", wx.OK | wx.ICON_WARNING,
                              self)
                return
        self.set_background(settings.PROJECT_LAUNCHER.get(), not on, voice)

    def _on_project_launcher(self, _event=None):
        # No projects folder leaves the dialog's switch disabled and its text
        # saying to set one, so the obstacle and the explanation arrive
        # together rather than as a message box of its own.
        on = settings.PROJECT_LAUNCHER.get()
        if background_dialog.ask_launcher(self, on,
                                          bool(project_tools.projects_root())):
            self.set_background(not on, settings.ASSISTANT.get())

    def set_background(self, launcher_on, assistant_on, voice=None):
        """The Tools menu's switches. Voice input stays as it is. `voice`: the
        assistant's, when just chosen."""
        feature_switches.apply(self, launcher_on, assistant_on,
                               report=self._background_report, voice=voice)

    def _background_report(self, problem, note):
        self.notify(problem or note, "Claudio in the background")

    # ---- Self Drive in this conversation ---------------------------------

    @property
    def drive(self):
        """This conversation's drive, built on first use and kept for the
        window's life."""
        if self._drive is None:
            from selfdrive import driver as sd_driver
            from selfdrive import preferences as sd_preferences
            from ui.drive_dialog import DriveWindow

            # Kept, so spoken words can be matched to its dialog
            # (`takes_spoken_for`).
            self._drive_window = DriveWindow()
            self._drive = sd_driver.Driver(
                # Replaced on every drive by the mode start_drive is given.
                options=sd_preferences.options(mode=drive_choices.SUPERVISED),
                on_line=lambda text: wx.CallAfter(
                    self.transcript.append, "Self Drive", text
                ),
                # Without it, take over tells Claude only that the user stepped
                # in, with no reason.
                on_take_over=lambda prompt: ask_take_over(self, prompt),
                window=self._drive_window,
                # While it runs, the voice key pressed in the app being
                # driven sends its words here (`VoiceListener.drive_changed`).
                on_active=lambda active: peers.tell_drive(self._hwnd, active),
            )
            saved = settings.read_all()
            self._drive.allowed = settings.SELFDRIVE_FROM_CHAT.get(saved)
            mode = settings.SELFDRIVE_CHAT_MODE.get(saved)
            if mode in drive_choices.MODES:
                self._drive.default_mode = mode
        return self._drive

    def _drive_active(self):
        """A drive is RUNNING. Never build the drive to ask: `drive` exists
        for the window's whole life, and Driver.active is what says a run is
        on."""
        return self._drive is not None and self._drive.active

    def live_drive(self):
        """The Driver while a drive is running, else None. Any thread."""
        return self._drive if self._drive_active() else None

    def takes_spoken_for(self, hwnd):
        """Whether words spoken to the window `hwnd` are this frame's: it is
        this frame, or, while a drive is on, the drive's dialog or take over
        box. Any thread."""
        if hwnd == self._hwnd:
            return True
        if not self._drive_active():
            return False
        from ui import take_over_dialog

        return (self._drive_window.owns(hwnd)
                or take_over_dialog.box_handle() == hwnd)

    def _drive_tools(self):
        """The driving tools, on every engine this window builds.

        REGISTERED ALWAYS, REFUSED UNTIL ALLOWED. An MCP server is fixed when
        its engine is built, so adding one later means rebuilding the engine,
        which ends the conversation. `tools.Pending` refuses every driving tool
        until a drive starts.

        `allowed_tools` is NOT set: it RESTRICTS a session to what it names,
        which would strip this conversation of everything else."""
        if not features.SELF_DRIVE:
            return {}
        from selfdrive import tools as sd_tools

        return {sd_tools.SERVER_NAME: sd_tools.build_server(
            sd_tools.Pending(self.drive))}

    # ---- web pages -------------------------------------------------------

    def _on_support(self, _event=None):
        self.open_support_page()

    def _on_tutorial(self, _event=None):
        self.open_page(TUTORIAL_URL, "the Claudio tutorial", "Tutorial")

    def open_support_page(self):
        self.open_page(SUPPORT_URL, "the page about supporting Claudio",
                       "Support")

    def open_page(self, url, what, speaker):
        """Open a web page in the user's browser and say so. The browser
        arriving is the only other sign anything happened, and it can take
        seconds; when it cannot be opened, the address is written into the
        conversation so it can be copied."""
        if open_in_browser(url):
            self._say(f"Opening {what} in the browser.")
        else:
            self.notify(
                f"Could not open a browser automatically. The page is {url}",
                speaker)

    # ---- account and help ------------------------------------------------

    def _on_account_info(self, _event=None):
        # `claude auth status` shells out, so it runs off the GUI thread, with
        # something said straight away.
        self.transcript.announce("Fetching account info, please wait.")

        run_off_ui(updater.auth_status, self._show_account_info,
                   lambda exc: self._show_account_info(
                       {"error": f"Could not read the account: {exc}"}),
                   owner=self, name="account-info")

    def _show_account_info(self, data):
        self._show_modal(AccountInfoDialog, data)

    def _on_user_guide(self, _event=None):
        self._show_modal(UserGuideDialog)

    def _on_about(self, _event=None):
        self._show_modal(AboutDialog)

    def _show_modal(self, dialog_class, *args):
        dlg = dialog_class(self, *args)
        try:
            dlg.ShowModal()
        finally:
            dlg.Destroy()
        self.transcript.focus_input()

    # ---- the launcher's tray and closing ---------------------------------

    def _log_open(self, sentence):
        """`project_tools`' report of a request to open a project, on the
        engine's thread."""
        line = f"{time.strftime('%H:%M')}  {sentence}"
        wx.CallAfter(self.open_log.insert, 0, line)

    def show_from_tray(self):
        """On screen and in front (`foreground.activate`). The Claudio that
        asked for it has granted this process the right
        (`peers.show_assistant`)."""
        # Listed while it has a window to switch to (`BackgroundHost`).
        foreground.set_listed(True)
        self.Show()
        self.Iconize(False)
        foreground.activate(self)
        self.transcript.focus_input()

    def exit_app(self):
        """Exit on the menu. In the Project Launcher it ends the whole
        background Claudio, as Exit on the tray icon does. In the Assistant it
        closes the window, which ends the background only when nothing else is
        running: Exit there must not take the Voice Assistant down with it."""
        if self.launcher:
            self.background.exit()
            return
        if self.background:
            self.Close()
            return
        self.close_for_good()

    def close_for_good(self):
        """Really close, where closing a background window only hides it."""
        self._exiting = True
        self.Close(force=True)

    def _on_close(self, event):
        if self.background and not self._exiting and event.CanVeto():
            # Alt+F4 and the close button put a background window back in the
            # tray; Exit on the tray icon's menu ends it.
            event.Veto()
            if self.IsShown():
                chrome.save_window_state(self)
            self.Hide()
            # Not inline: with nothing left to run for, this window WAS the
            # reason the process existed and closing it ends it, and with the
            # Voice Assistant off the Assistant's window is closed for good.
            # Either destroys this window, which is still handling the event
            # that got here.
            wx.CallAfter(self.background.window_hidden)
            return
        try:
            # The process may carry on without this window.
            peers.withdraw(self.updates, self._prompt_taker,
                           self.remote.peer_turn_on)
            self.listen_lock.close()
            # The engine is about to go, so no turn end will reach a drive
            # still running: it would stay busy, watching the keyboard and
            # ticking, in a background process that outlives this window.
            if self._drive is not None:
                self._drive.finish()
            if self.IsShown():
                # Windows share one size, so a hidden one is left out: the
                # launcher and a `refused` window would hand every ordinary
                # window a size it was never given. The Assistant's counts
                # whenever it is on screen, since it is a window somebody
                # sizes.
                chrome.save_window_state(self)
            if self._activity_timer.IsRunning():
                self._activity_timer.Stop()
            self.history.close()
            self.app_updates.close()
            self.updates.close()
            if self.engine:
                self.engine.shutdown()
            self._stream_log.close()
            self._focus_log.close()
            self._swap_claim(None)
        finally:
            self.Destroy()
