"""The Permission rules window's words, from the CLI's list_permission_rules
answer, in the CLI's own shapes."""

import os

import permission_rules


STATE = {
    "rules": [
        {"behavior": "allow", "source": "cliArg",
         "rule": "WebFetch(domain:example.com)", "editability": "session"},
        {"behavior": "deny", "source": "cliArg", "rule": "Bash(rm *)",
         "description": {"prefix": "Any Bash command starting with ",
                         "emphasis": "rm"},
         "editability": "session"},
        {"behavior": "deny", "source": "localSettings", "rule": "PowerShell",
         "description": {"prefix": "Any use of the ",
                         "emphasis": "PowerShell", "suffix": " tool"},
         "editability": "persistent"},
    ],
    "workspaceDirectories": [{"path": r"C:\Other", "source": "session"}],
    "originalCwd": r"C:\Projects\Hydra",
    "managedOnly": False,
}


def test_the_first_line_counts_by_behaviour():
    assert permission_rules.summary(STATE) == (
        "3 rules: 1 allowed without asking, 2 never allowed.")


def test_no_rules_says_so():
    assert permission_rules.report({"rules": []}).startswith(
        "There are no permission rules.")


def test_a_rule_reads_plainly_then_as_written_then_where_from():
    line = permission_rules.describe_rule(STATE["rules"][1])
    assert line == ("Any Bash command starting with rm: Bash(rm *). From "
                    "Claudio, when it started Claude. Lasts for this "
                    "conversation only.")


def test_a_saved_rule_names_its_file():
    line = permission_rules.describe_rule(STATE["rules"][2],
                                          STATE["originalCwd"])
    assert os.path.join(r"C:\Projects\Hydra", ".claude",
                        "settings.local.json") in line


def test_the_report_groups_and_lists_folders():
    text = permission_rules.report(STATE)
    assert text.index("Allowed without asking, 1:") < text.index(
        "Never allowed, 2:")
    assert "Other folders Claude can work in, 1:" in text
    assert r"C:\Other. From an approval in this conversation." in text


def test_invisible_characters_are_written_out():
    line = permission_rules.describe_rule(
        {"behavior": "allow", "source": "session",
         "rule": "Bash(ls\u200b)", "editability": "session"})
    assert "[U+200B]" in line


def test_errors_and_a_bad_answer_do_not_break_it():
    text = permission_rules.report({"rules": [], "errors": [
        {"file": "settings.json", "message": "Unexpected token"}, "plain"]})
    assert "settings.json. Unexpected token" in text and "plain" in text
    assert permission_rules.report(None).startswith("There are no")


def test_user_settings_follow_claude_config_dir(monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", r"C:\Elsewhere")
    assert permission_rules.settings_file("userSettings", None) == (
        os.path.join(r"C:\Elsewhere", "settings.json"))
