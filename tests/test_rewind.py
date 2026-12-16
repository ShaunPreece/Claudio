"""Rewinding: the prompts it can go back to, from a live session and from
saved history, where the conversation is cut, and the words for what it would
do. The answers are in the shapes Claude Code 2.1.310 gives."""

from types import SimpleNamespace

import pytest

import engine_events as ev
import rewind
from engine import ControlRequestFailed, Engine
from helpers import tab_stops, windows_only
from history import before, prompt_points
from ui.main_frame import MainFrame
from voice import prompt as voice_prompt


def test_checkpoints_keep_only_the_users_own_words():
    points = rewind.Checkpoints()
    points.add("a", "fix the login bug")
    points.add("a", "fix the login bug")
    points.add("b", "<task-notification>done</task-notification>")
    points.add("c", "[Request interrupted by user]")
    points.add("d", voice_prompt.wrap("what time is it"))
    points.add("", "no id")
    assert points.newest_first() == [("d", "what time is it"),
                                     ("a", "fix the login bug")]
    assert points.text_of("a") == "fix the login bug"


def test_a_row_is_one_line_and_cut_short():
    assert rewind.row("first line\n\nsecond") == "first line second"
    long = rewind.row("word " * 50)
    assert long.endswith("...") and len(long) <= rewind.ROW_CHARS + 3


@windows_only
def test_the_confirmation_counts_from_the_rewinds_side():
    # Undoing the Edit from "one" to "two": one line out, one back.
    body, files = rewind.confirmation(
        "change one to two",
        {"canRewind": True, "filesChanged": [r"C:\p\src\a.py", r"D:\other\b.py"],
         "insertions": 1, "deletions": 1},
        r"C:\p")
    lines = body.split("\n")
    assert files
    assert lines[0] == "Rewind to before your message: change one to two"
    assert "Claude changed 2 files since then." in body
    assert "removes 1 line and restores 1 line" in body
    assert r"src\a.py" in lines and r"D:\other\b.py" in lines


def test_with_nothing_changed_only_the_conversation_is_offered():
    body, files = rewind.confirmation("x", {"canRewind": True, "filesChanged": []},
                                      "C:\\")
    assert not files
    assert "Claude has not changed any files since then." in body


def test_a_failed_dry_run_still_offers_the_conversation():
    body, files = rewind.confirmation("x", {}, "C:\\", error="Timed out.")
    assert not files
    assert body.endswith("cannot be undone from there. Timed out.")
    _body, files = rewind.confirmation(
        "x", {"canRewind": False, "error": "No checkpoint.",
              "filesChanged": [r"C:\a.py"]}, "C:\\")
    assert not files


def test_a_long_file_list_is_counted():
    files = [rf"C:\p\f{i}.py" for i in range(13)]
    body, _files = rewind.confirmation("x", {"canRewind": True, "filesChanged": files},
                                       r"C:\p")
    assert "and 3 more." in body and "f9.py" in body and "f10.py" not in body


def test_rewound_says_where_the_message_went():
    assert rewind.rewound("fix it") == (
        "Rewound to before your message \"fix it\". It is in the message box "
        "to change and send.")
    assert "new conversation" in rewind.rewound("fix it", fresh=True)


def test_done_names_skipped_files():
    assert rewind.done("x", {"canRewind": True, "skippedLinks": 0}) == (
        "Claude's file changes since your message \"x\" are undone.")
    assert "2 files could not be put back" in rewind.done("x", {"skippedLinks": 2})


def message(kind, uuid, content):
    return SimpleNamespace(type=kind, uuid=uuid,
                           message={"role": kind, "content": content})


def test_saved_history_gives_text_prompts_only():
    messages = [
        message("user", "u1", "make a file"),
        message("assistant", "a1", [{"type": "text", "text": "ok"}]),
        message("user", "u2", [{"type": "tool_result", "content": "done"}]),
        message("user", "u3", [{"type": "text", "text": "and another"}]),
    ]
    assert prompt_points(messages) == [("u1", "make a file", False),
                                       ("u3", "and another", False)]


def tool(name):
    return [{"type": "tool_use", "name": name, "input": {}}]


def test_saved_history_marks_the_prompts_a_command_ran_after():
    messages = [
        message("user", "u1", "make a file"),
        message("assistant", "a1", tool("Write")),
        message("user", "u2", "add to it"),
        message("assistant", "a2", tool("PowerShell")),
        message("user", "r2", [{"type": "tool_result", "content": "done"}]),
        message("assistant", "a3", tool("Bash")),
        message("user", "u3", "thanks"),
    ]
    assert prompt_points(messages) == [("u1", "make a file", False),
                                       ("u2", "add to it", True),
                                       ("u3", "thanks", False)]


def test_a_command_counts_for_every_earlier_prompt_and_no_later_one():
    points = rewind.Checkpoints()
    points.add("a", "first")
    points.note_tool("Write")
    points.add("b", "second")
    points.note_tool("PowerShell")
    points.add("c", "third")
    assert points.commands_since("a") and points.commands_since("b")
    assert not points.commands_since("c")
    assert not points.commands_since("gone")


def test_a_command_after_a_dropped_prompt_counts_for_the_one_before():
    points = rewind.Checkpoints()
    points.add("a", "first")
    points.add("t", "<task-notification>done</task-notification>", commands=True)
    points.add("b", "second")
    assert points.commands_since("a") and not points.commands_since("b")


def test_a_command_before_any_prompt_is_forgotten():
    points = rewind.Checkpoints()
    points.note_tool("Bash")
    points.add("a", "first")
    assert not points.commands_since("a")
    points.clear()
    assert len(points) == 0


def test_the_confirmation_names_commands_with_no_file_changes():
    body, files = rewind.confirmation(
        "x", {"canRewind": True, "filesChanged": []}, "C:\\", commands=True)
    assert not files
    assert "Claude has not changed any files with its file tools since then." in body
    assert body.endswith("Claude ran commands since then, and a rewind does not "
                         "undo anything they changed.")


def test_the_confirmation_names_commands_beside_file_changes():
    body, files = rewind.confirmation(
        "x", {"canRewind": True, "filesChanged": [r"C:\p\a.py"]}, r"C:\p",
        commands=True)
    assert files
    assert "Claude also ran commands since then" in body
    assert "Only changes made with Claude's file tools" not in body


def test_the_confirmation_names_commands_when_files_cannot_be_undone():
    body, _files = rewind.confirmation("x", {}, "C:\\", error="Timed out.",
                                       commands=True)
    assert "cannot be undone from there. Timed out." in body
    assert "Claude ran commands since then" in body


def test_the_cut_is_the_message_before_the_prompt():
    messages = [message("user", "u1", "make a file"),
                message("assistant", "a1", "ok"),
                message("user", "u2", "and another"),
                message("assistant", "a2", "ok")]
    assert [m.uuid for m in before(messages, "u2")] == ["u1", "a1"]
    assert before(messages, "u1") == []
    assert before(messages, "gone") is None


def test_the_cut_reaches_the_cli_unguarded():
    eng = Engine(lambda *_a: None, permission_handler=None, resume="s",
                 resume_at="a1")
    options = eng._build_options()
    assert options.resume == "s" and options.resume_session_at == "a1"
    # resume_drops_turn refuses a cut that drops more than one turn.
    assert options.resume_drops_turn is None


def test_the_engine_reports_each_prompt_echo_and_skips_tool_results():
    from claude_agent_sdk import TextBlock, ToolResultBlock, UserMessage
    seen = []
    eng = Engine(seen.append, permission_handler=None)
    eng._note_prompt(UserMessage(content="hello", uuid="u1"))
    eng._note_prompt(UserMessage(content=[ToolResultBlock(tool_use_id="t",
                                                          content="x")], uuid="u2"))
    eng._remote_prompts.add("u3")
    eng._note_prompt(UserMessage(content=[TextBlock(text="from the phone")], uuid="u3"))
    assert seen == [ev.Prompt("u1", "hello"),
                    ev.Prompt("u3", "from the phone"),
                    ev.RemotePrompt("from the phone")]


def test_the_engine_answers_the_rewind_and_asks_a_dry_run_by_flag(
        running_engine):
    asked = []

    async def control(request, timeout=None):
        asked.append(request)
        return {"canRewind": True, "filesChanged": [r"C:\p\a.txt"]}

    running_engine._control = control
    assert running_engine.rewind_files("u1", True).result(5)["canRewind"]
    running_engine.rewind_files("u1", False).result(5)
    assert asked == [
        {"subtype": "rewind_files", "user_message_id": "u1", "dry_run": True},
        {"subtype": "rewind_files", "user_message_id": "u1"}]


# ---- the window's side: dry run, confirmation, files, conversation ---------

class RewindEngine:
    """Answers each rewind_files with the next of `answers`: a dict, or an
    exception to fail with."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.asked = []

    def rewind_files(self, uuid, dry_run):
        import concurrent.futures
        self.asked.append((uuid, dry_run))
        future = concurrent.futures.Future()
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            future.set_exception(answer)
        else:
            future.set_result(answer)
        return future

    def is_busy(self):
        return False


class Window:
    """The rewind half of MainFrame on a stand-in: a bare MainFrame tests
    false, as a destroyed window does, so no answer would reach it. Its
    dialogs are `Dialog`, which choose `action`."""

    _choose_rewind = MainFrame._choose_rewind
    _rewind_files = MainFrame._rewind_files
    _confirm_rewind = MainFrame._confirm_rewind
    _files_rewound = MainFrame._files_rewound

    def __init__(self, app, engine):
        self.engine = engine
        self.cwd = r"C:\p"
        self.checkpoints = rewind.Checkpoints()
        self.checkpoints.add("u1", "change one to two")
        self.notified, self.conversation, self.confirmed = [], [], []
        self.action = None
        self.settle = app.ProcessPendingEvents

    def _rewind_refusal(self):
        return None

    def set_status(self, text):
        pass

    def show_state(self):
        pass

    def notify(self, text):
        self.notified.append(text)

    def _say(self, text):
        self.notified.append(text)

    def _rewind_conversation(self, uuid, prompt, files_done=""):
        self.conversation.append((uuid, prompt, files_done))


class Dialog:
    """Both rewind dialogs: records what it was shown, picks u1, and is
    answered with the window's `action`, or cancelled when it has none."""

    def __init__(self, parent, *shown):
        parent.confirmed.append(shown)
        self.parent = parent
        self.chosen = ("u1", "change one to two")
        self.action = parent.action

    def ShowModal(self):
        import wx
        return wx.ID_OK if self.action else wx.ID_CANCEL

    def Destroy(self):
        pass


@pytest.fixture
def window(app, monkeypatch):
    from ui import main_frame
    monkeypatch.setattr(main_frame.sounds, "play", lambda name: None)
    monkeypatch.setattr(main_frame, "RewindDialog", Dialog)
    monkeypatch.setattr(main_frame, "RewindConfirmDialog", Dialog)
    return lambda *answers: Window(app, RewindEngine(*answers))


DRY = {"canRewind": True, "filesChanged": [r"C:\p\a.txt"], "insertions": 1,
       "deletions": 1}


def choose_then_cancel(made):
    """Pick the prompt, then cancel the confirmation the dry run opens."""
    made.action = rewind.BOTH
    made._choose_rewind()
    made.action = None
    made.settle()


def confirm(made, action):
    made.action = action
    made._confirm_rewind("u1", "change one to two", DRY, None)
    made.settle()


def test_the_dry_run_answer_opens_the_confirmation(window):
    made = window(DRY)
    choose_then_cancel(made)
    assert made.engine.asked == [("u1", True)]
    body, files = made.confirmed[-1]
    assert "Claude changed 1 file since then." in body and files


def test_the_confirmation_says_when_claude_ran_commands(window):
    made = window({"canRewind": True, "filesChanged": []})
    made.checkpoints.note_tool("PowerShell")
    choose_then_cancel(made)
    body, files = made.confirmed[-1]
    assert "Claude ran commands since then" in body and not files


def test_a_dry_run_that_fails_still_opens_the_confirmation(window):
    made = window(ControlRequestFailed("Claude has stopped."))
    choose_then_cancel(made)
    body, files = made.confirmed[-1]
    assert body.endswith("Claude has stopped.") and not files


def test_both_rewinds_the_files_first_then_the_conversation(window):
    made = window({"canRewind": True, "skippedLinks": 0})
    made.action = rewind.BOTH
    made._confirm_rewind("u1", "change one to two", DRY, None)
    assert made.conversation == []
    made.settle()
    assert made.engine.asked == [("u1", False)]
    assert made.conversation == [("u1", "change one to two", rewind.done(
        "change one to two", {"canRewind": True, "skippedLinks": 0}))]
    assert made.notified == []


def test_files_only_leaves_the_conversation(window):
    made = window({"canRewind": True, "skippedLinks": 0})
    confirm(made, rewind.FILES)
    assert made.conversation == []
    assert made.notified == [
        "Claude's file changes since your message \"change one to two\" are undone."]


def test_a_failed_file_rewind_leaves_the_conversation_too(window):
    made = window(ControlRequestFailed("Claude Code did not answer."))
    confirm(made, rewind.BOTH)
    assert made.conversation == []
    assert made.notified == [
        "Could not undo Claude's file changes. Claude Code did not answer. "
        "The conversation was not rewound either."]


def test_a_refused_file_rewind_says_the_clis_reason(window):
    made = window({"canRewind": False, "error": "No checkpoint."})
    confirm(made, rewind.FILES)
    assert made.notified == ["Could not undo Claude's file changes. No checkpoint."]


@pytest.mark.usefixtures("no_focus")
def test_the_picker_lists_newest_first_with_the_list_focused_first(app):
    from ui.rewind_dialog import RewindDialog
    dialog = RewindDialog(None, [("u2", "second"), ("u1", "first")])
    try:
        assert dialog.list.GetString(0) == "second"
        assert tab_stops(dialog)[0] is dialog.list
    finally:
        dialog.Destroy()


@pytest.mark.usefixtures("no_focus")
@pytest.mark.parametrize("files, labels", [
    (True, ["&Cancel", "Rewind conversation &and files",
            "Rewind conversation &only", "Undo &file changes only"]),
    (False, ["&Cancel", "&Rewind the conversation"]),
])
def test_the_confirmation_offers_what_can_be_put_back_with_cancel_first(
        app, files, labels):
    import wx

    from ui.rewind_dialog import RewindConfirmDialog
    dialog = RewindConfirmDialog(None, "Rewind to before your message: x", files)
    try:
        buttons = [w for w in dialog.panel.GetChildren() if isinstance(w, wx.Button)]
        assert [b.GetLabel() for b in buttons] == labels
        assert buttons[0].GetId() == wx.ID_CANCEL
    finally:
        dialog.Destroy()
