"""The Commands dialog: the CLI's command list as rows, details and searches,
Claudio's own commands among them, and the dialog built hidden, so nothing is
shown and focus does not move.

The entry shapes are the CLI's own.
"""

import pytest

import slash_commands


ENTRIES = [
    {"name": "compact", "description": "Free up context by summarizing the "
     "conversation so far", "argumentHint": "<optional custom summarization "
     "instructions>", "builtin": True},
    {"name": "clear", "description": "Start a new session with empty context; "
     "previous session stays on disk (resumable with /resume)",
     "argumentHint": "[name]", "aliases": ["reset", "new"], "builtin": True},
    {"name": "context", "description": "Show current context usage",
     "argumentHint": "", "builtin": True},
    {"name": "deep-research", "description": "Deep research harness — "
     "fan-out web searches. Then a report.", "argumentHint": ""},
    {"name": "codeaudit:audit", "description": "(codeaudit) Audit a project.",
     "argumentHint": "[folder] [report-only]"},
    {"name": "agents", "description": "(removed) Ask Claude to create/manage "
     "subagents", "argumentHint": "", "builtin": True},
    {"name": "extra-usage", "description": "Renamed to /usage-credits",
     "argumentHint": "", "builtin": True},
    {"name": "__remote-workflow", "description": "Server sessions only",
     "builtin": True},
    {"name": "workflow-launch-exec", "description": "Execute a handoff",
     "builtin": True},
]


def by_name(commands):
    return {c.name: c for c in commands}


def test_commands_no_one_can_run_are_left_out_and_claudios_are_added():
    names = [c.name for c in slash_commands.all_commands(ENTRIES)]
    assert names == sorted(names)
    for gone in ("agents", "extra-usage", "__remote-workflow",
                 "workflow-launch-exec"):
        assert gone not in names
    for kept in ("compact", "clear", "codeaudit:audit", "rewind", "resume"):
        assert kept in names


def test_a_dash_the_cli_writes_is_not_left_for_the_reader():
    research = by_name(slash_commands.parse(ENTRIES))["deep-research"]
    assert research.description.startswith("Deep research harness, fan-out")
    assert slash_commands.row(research) == (
        "deep-research: Deep research harness, fan-out web searches.")


def test_names_starting_with_the_search_lead_then_names_then_descriptions():
    commands = slash_commands.all_commands(ENTRIES)
    found = [c.name for c in slash_commands.matching(commands, "/co")]
    assert found[:3] == ["codeaudit:audit", "compact", "context"]
    assert [c.name for c in slash_commands.matching(commands, "reset")] == ["clear"]
    described = [c.name for c in slash_commands.matching(commands, "summariz")]
    assert described == ["compact"]
    assert slash_commands.matching(commands, "nothing like it") == []
    assert len(slash_commands.matching(commands, "  ")) == len(commands)


def test_details_say_where_a_command_comes_from_and_what_use_does():
    commands = by_name(slash_commands.all_commands(ENTRIES))
    clear = slash_commands.details(commands["clear"])
    assert clear.startswith("/clear [name]\n\nStart a new session")
    assert "Also typed as /reset, /new." in clear
    assert "Comes with Claude Code." in clear
    assert "Sessions menu, New conversation, Ctrl+N" in clear
    assert clear.endswith("Type what goes after it, then send.")
    assert "From the codeaudit plugin." in slash_commands.details(
        commands["codeaudit:audit"])
    assert "One of your skills" in slash_commands.details(
        commands["deep-research"])
    context = slash_commands.details(commands["context"])
    assert context.endswith("Use puts /context in the message box.")
    rewind = slash_commands.details(commands["rewind"])
    assert "Ctrl+Shift+Z" in rewind and rewind.endswith("Use opens it.")


def test_a_command_goes_to_the_start_of_the_message_and_keeps_its_words():
    commands = by_name(slash_commands.all_commands(ENTRIES))
    compact, context = commands["compact"], commands["context"]
    assert slash_commands.put_in_draft("", compact) == "/compact "
    assert slash_commands.put_in_draft("", context) == "/context"
    assert slash_commands.put_in_draft("keep the plan", compact) == (
        "/compact keep the plan")
    assert slash_commands.put_in_draft("/clear keep the plan", compact) == (
        "/compact keep the plan")
    assert slash_commands.put_in_draft("/clear", context) == "/context"


# ---- the dialog and the frame ---------------------------------------------

wx = pytest.importorskip("wx")


@pytest.fixture
def dialog(app, no_focus):
    from ui.commands_dialog import CommandsDialog
    dlg = CommandsDialog(None, slash_commands.all_commands(ENTRIES))
    yield dlg
    dlg.Destroy()


def test_searching_narrows_the_list_and_selects_the_best_match(dialog):
    everything = dialog.list.GetCount()
    dialog.search.SetValue("cont")
    assert 1 < dialog.list.GetCount() < everything
    assert dialog.selected().name == "context"
    assert dialog.details.GetValue().startswith("/context")
    dialog.search.SetValue("zzz")
    assert dialog.list.GetCount() == 0 and dialog.selected() is None
    assert dialog.details.GetValue() == ""


def test_every_claudio_command_has_something_to_run():
    import inspect

    from ui import main_frame
    source = inspect.getsource(main_frame.MainFrame._command_actions)
    for command in slash_commands.CLAUDIO_COMMANDS:
        assert f'"{command.action}":' in source
