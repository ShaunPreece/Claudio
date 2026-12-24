"""Every window Claudio shows, each built as the app builds it but with sample
content, for the layout checks (`layout.py`, `test_layout.py`) and the
photographs (`DevTools/layout_check.py`).

The samples are the longest realistic content where length matters: the
widest status text, a diff, a plan, a long command list. A window added to
the app belongs here, or its layout is never checked.

Import with `Project` and `tests` on the path and a wx.App running.
"""

import concurrent.futures
import datetime
from types import SimpleNamespace
from typing import TYPE_CHECKING

import wx

import elicitation
import slash_commands
import sounds
import tasks
from helpers import settings_arguments
from selfupdate import indexfile, phrases
from selfupdate.versions import UpdateVersion


if TYPE_CHECKING:
    from ui.conversation import Conversation


_PLAN = "\n".join(
    ["# Plan", "", "1. Split the Voice page into three tabs.",
     "2. Size each explanation box to its text.",
     "3. Check every window's layout at 100% and 200%."]
    + [f"- Detail line {n}, long enough to wrap across most of the box."
       for n in range(1, 30)])

_COMMANDS = [
    {"name": "compact", "description": "Free up context by summarizing the "
     "conversation so far", "argumentHint": "<optional custom summarization "
     "instructions>", "builtin": True},
    {"name": "clear", "description": "Start a new session with empty context; "
     "previous session stays on disk (resumable with /resume)",
     "argumentHint": "[name]", "aliases": ["reset", "new"], "builtin": True},
    {"name": "context", "description": "Show current context usage",
     "argumentHint": "", "builtin": True},
]

_FORM = {"mcp_server_name": "calendar", "message": "Which calendar should the "
         "event go in, and who should be invited?",
         "requested_schema": {"properties": {
             "calendar": {"type": "string", "title": "Calendar"},
             "guests": {"type": "integer", "title": "Number of guests"},
             "notify": {"type": "boolean", "title": "Email the guests"}}}}
_URL = {"mcp_server_name": "calendar", "message": "Sign in to your calendar "
        "to let Claude read and add events.", "mode": "url",
        "url": "https://example.com/sign-in?client=claudio&scope=calendar"}

_SESSION = SimpleNamespace(last_modified=1_761_000_000_000, custom_title=None,
                           summary="Splitting the Voice page of App settings",
                           first_prompt=None, session_id="x")


class MainWindow(wx.Frame):
    """MainFrame's own body and status bar on a bare frame, with the longest
    text each status field can hold, at 1280 by 700 DIPs or the screen's work
    area if that is smaller, as a maximised window would be. A 1920 pixel
    screen at 175% is only 1097 DIPs wide, and Windows clamps a window larger
    than the screen to the screen plus its borders. The real frame cannot be
    built here: building it starts Claude, claims its folder and serves the
    other windows."""

    _theme = "light"
    # Made by MainFrame._build_body.
    transcript: "Conversation"

    def __init__(self):
        from ui import main_frame

        super().__init__(None, title="Example. Claudio Project")
        wanted = self.FromDIP(wx.Size(1280, 700))
        area = wx.Display(max(wx.Display.GetFromWindow(self), 0)).GetClientArea()
        self.SetSize(min(wanted.width, area.width), min(wanted.height, area.height))
        main_frame.MainFrame._build_body(self)
        main_frame.MainFrame._build_status_bar(self)
        for field, text in enumerate(main_frame.longest_status_texts()):
            self.SetStatusText(text, field)
        self.transcript.append("You", "Split the Voice page into three.")
        self.transcript.append("Claude", "Done. **Voice** keeps the key.")

    def _on_typed(self, _text):
        pass

    def _on_stop(self, *_args):
        pass

    def _copy_code_to_clipboard(self, *_args):
        pass

    def _on_code_list(self, *_args):
        pass


def _app_update():
    from helpers import index_json
    from ui.app_update_dialog import AppUpdateDialog

    offer = indexfile.parse(index_json(
        notes="Fixed the thing you reported.\n\nApp settings has new tabs."))
    running = UpdateVersion.parse("1.28.0")
    return AppUpdateDialog(
        None, phrases.confirm_title(offer.version),
        phrases.confirm_heading(offer.version),
        phrases.confirm_body(running, offer, datetime.date(2026, 10, 24)),
        lambda: None)


def _claude_update():
    """The update window at its widest: an unanswered check, with all three
    buttons."""
    from ui.claude_update_dialog import ClaudeUpdateDialog

    dialog = ClaudeUpdateDialog(None, lambda: None, lambda: None,
                                lambda: None)
    dialog.offer(
        "Could not check for Claude Code updates",
        "Claudio could not find out whether a Claude Code update is "
        "available. Installed version 2.1.275. This usually means the check "
        "timed out, or the tool that installed Claude Code is not available "
        "on this PC. It does NOT mean you are up to date. Update anyway runs "
        "the update regardless, and Details shows how Claude Code is "
        "installed.", "&Update anyway", details=True)
    return dialog


def _attach():
    from ui.attach_dialog import AttachDialog

    def ask(_query):
        future = concurrent.futures.Future()
        future.set_result(["Project\\ui\\settings_dialog.py", "README.md"])
        return future

    return AttachDialog(None, "C:\\Projects\\Claudio", ask)


def _voice_question():
    from ui import feature_switches
    from ui.choice_dialog import ChoiceDialog

    return ChoiceDialog(
        None, feature_switches.VOICE_QUESTION, "Voice Assistant voice",
        [label for _value, label in feature_switches.voice_choices()],
        step=True)


def _launcher_status():
    from ui.launcher_status_dialog import LauncherStatusDialog

    remote = SimpleNamespace(active=True, problem=None, auto=True,
                             url="https://claude.ai/code/session",
                             listed_name="Claudio: Project Launcher on Legion")
    frame = SimpleNamespace(remote=remote,
                            updates=SimpleNamespace(paused=False),
                            open_log=["18:42  Hydra: opened.",
                                      "18:50  Claudio: opened."])
    return LauncherStatusDialog(None, frame)


def _mcp():
    from ui.mcp_dialog import McpDialog

    servers = {"mcpServers": [
        {"name": "hydra", "status": "connected"},
        {"name": "calendar", "status": "needs-auth"},
        {"name": "files", "status": "failed", "error": "spawn ENOENT"}]}
    return McpDialog(None, servers, lambda: None, lambda *_a: None,
                     lambda _n: None, lambda *_a: None, lambda *_a: None, set,
                     lambda _n: None)


def _progress():
    from ui.progress_dialog import ProgressDialog

    return ProgressDialog(None, "Installing Claude Code",
                          "Installing Claude Code.", "Progress:",
                          lambda _dialog: None, still="installing")


def _settings():
    from ui.settings_dialog import SettingsDialog

    arguments = settings_arguments()
    arguments.update(
        cue_states=[(key, label, True) for key, label in sounds.CUES_IN_ORDER],
        thinking_styles=sounds.THINKING_STYLES,
        projects_root="C:\\Projects")
    return SettingsDialog(None, **arguments)


def _tasks():
    from ui.tasks_dialog import TasksDialog

    board = tasks.TaskBoard(lambda: 100.0)
    board.apply("task_started", {"task_id": "cmd", "description": "Run the "
                "whole test suite on a hidden desktop", "is_backgrounded": True,
                "task_type": "local_bash"})
    board.apply("task_started", {"task_id": "agent", "description": "Research",
                                 "is_backgrounded": True,
                                 "task_type": "local_agent"})
    return TasksDialog(None, board, lambda _id: None, lambda _id: None)


def windows():
    """(name, build) for every window, in no particular order. `build`
    returns the window unshown; the caller destroys it."""
    from permission_step import Step
    from ui.about_dialog import AboutDialog
    from ui.account_info_dialog import AccountInfoDialog
    from ui.approval_dialog import ApprovalDialog
    from ui.background_dialog import BackgroundFeatureDialog
    from ui.choice_dialog import ChoiceDialog
    from ui.claude_health import HealthDialog
    from ui.claude_report_dialog import ClaudeReportDialog
    from ui.commands_dialog import CommandsDialog
    from ui.copy_code_dialog import CopyCodeDialog
    from ui.drive_dialog import (
        _PAUSE_BUTTONS,
        _STEP_BUTTONS,
        PAUSE_TITLE,
        STEP_TITLE,
        DriveDialog,
    )
    from ui.elicitation_dialog import ElicitationFormDialog, ElicitationUrlDialog
    from ui.find_dialog import FindDialog
    from ui.mcp_add_dialog import McpAddDialog
    from ui.mcp_json_dialog import McpJsonDialog
    from ui.onboarding_dialog import OptionalFeaturesDialog, ProjectFolderDialog
    from ui.permission_setup import StepDialog, WaitDialog
    from ui.rewind_dialog import RewindConfirmDialog, RewindDialog
    from ui.session_dialog import SessionDialog
    from ui.sign_in import account_opening
    from ui.sign_in_dialog import _CodeDialog, _ResultDialog, _WaitingDialog
    from ui.take_over_dialog import TakeOverDialog
    from ui.user_guide_dialog import UserGuideDialog
    from ui.welcome_window import SetupRecord, SummaryDialog, WelcomeWindow

    account = {"loggedIn": True, "email": "someone@example.com",
               "authMethod": "claude.ai", "subscriptionType": "max",
               "orgName": "Example Organisation"}
    return [
        ("Main window", MainWindow),
        ("About", lambda: AboutDialog(None)),
        ("Account info", lambda: AccountInfoDialog(None, account)),
        ("Approval, command", lambda: ApprovalDialog(
            None, "Bash", {"command": "git status --short",
                           "description": "Show the working tree status"},
            always_label="&Always allow git status")),
        ("Approval, edit", lambda: ApprovalDialog(
            None, "Edit", {"file_path": "C:\\Projects\\Claudio\\README.md",
                           "old_string": "Python 3.10 or newer",
                           "new_string": "64-bit Python 3.12 or 3.13"})),
        ("Approval, plan", lambda: ApprovalDialog(
            None, "ExitPlanMode", {}, plan_text=_PLAN)),
        ("Claudio update", _app_update),
        ("Insert a file", _attach),
        ("Background feature", lambda: BackgroundFeatureDialog(
            None, "Project Launcher", "The Project Launcher is on.",
            "It opens projects on this PC from your phone.", "&Turn off")),
        ("Claude Code update", _claude_update),
        ("Claude Code installation report",
         lambda: ClaudeReportDialog(None)),
        ("Claude Code health, two copies", lambda: HealthDialog(
            None, "Two copies of Claude Code",
            "Claudio found two copies of Claude Code on this PC: one "
            "installed with npm, version 1.0.30, and one from Anthropic's "
            "installer, version 2.1.341.\n\nClaudio is using the npm copy, "
            "which is out of date.\n\nRemoving the npm copy is safe to do.",
            "&Remove the npm copy", "&Keep both")),
        ("Commands", lambda: CommandsDialog(
            None, slash_commands.all_commands(_COMMANDS))),
        ("Copy code", lambda: CopyCodeDialog(
            None, [{"text": "git status --short", "block": False},
                   {"text": "def main():\n    return 0\n", "block": True}])),
        ("Form from a server", lambda: ElicitationFormDialog(
            None, elicitation.read_request(_FORM))),
        ("Sign in from a server", lambda: ElicitationUrlDialog(
            None, elicitation.read_request(_URL))),
        ("Find", lambda: FindDialog(None, "", lambda _t: None)),
        ("Project Launcher status", _launcher_status),
        ("MCP servers", _mcp),
        ("Add an MCP server", lambda: McpAddDialog(None)),
        ("Add MCP servers from JSON", lambda: McpJsonDialog(None)),
        ("Optional features", lambda: OptionalFeaturesDialog(
            None, True, True, False, 140, 490, "double tap Control")),
        ("Voice question", _voice_question),
        ("Project folder", lambda: ProjectFolderDialog(None)),
        ("Self Drive", lambda: DriveDialog(
            STEP_TITLE, "This one cannot be undone, so I am asking. I will "
            "press Buy now.", _STEP_BUTTONS, "skip", lambda _a: None)),
        ("Self Drive paused", lambda: DriveDialog(
            PAUSE_TITLE, "You pressed a key, so Self Drive has paused.\n"
            "The task: check the attachments in Hydra.\nThe last thing "
            "done: press Send message.\nWhen you continue, Claude looks at "
            "the window again before doing anything.", _PAUSE_BUTTONS,
            "continue", lambda _a: None)),
        ("Progress", _progress),
        ("Rewind", lambda: RewindDialog(
            None, [("u2", "Split the Voice page"), ("u1", "Read the notes")])),
        ("Rewind, confirm", lambda: RewindConfirmDialog(
            None, "Rewind to before your message: Split the Voice page",
            True)),
        ("Resume a conversation", lambda: SessionDialog(None, [_SESSION])),
        ("App settings", _settings),
        ("Signing in", lambda: _WaitingDialog(None)),
        ("Signed in already", lambda: _WaitingDialog(
            None, account_opening(account))),
        ("Sign-in code", lambda: _CodeDialog(None, "Paste the code.", bool)),
        ("Sign-in result", lambda: _ResultDialog(
            None, "Not signed in", "The sign-in did not finish.", True)),
        ("Take over", lambda: TakeOverDialog(None, "What should Claude do "
                                                   "instead?")),
        ("Background tasks", _tasks),
        ("User guide", lambda: UserGuideDialog(None)),
        ("Welcome to Claudio", lambda: WelcomeWindow(lambda: None)),
        ("Setup summary", lambda: SummaryDialog(None, SetupRecord())),
        ("Links", lambda: ChoiceDialog(
            None, "&Links in the latest reply:", "Links",
            ["Example, https://example.com", "https://claude.ai"])),
        ("Permission step", lambda: StepDialog(
            None, "Permissions, 1 of 3: Microphone",
            "macOS asks before an app can use some things. Claudio asks for "
            "three things now, one at a time.\n\nClaudio needs the "
            "microphone to hear you.\n\nPress Continue, then Allow in the "
            "next dialog.", lambda dialog: None)),
        # Asks nothing: the step's request and check are stand-ins.
        ("Permission wait", lambda: WaitDialog(None, Step(
            key="accessibility", title="Accessibility", why="", how="",
            done="", later="", granted=lambda: False, ask=lambda: None,
            in_settings=True))),
    ]
