"""The words for the Permission rules window: the CLI's private
`list_permission_rules` answer read out as text. No wx.

The answer is the same data the terminal's /permissions lists: every rule the
session holds, from the settings files, from the command line Claudio started
Claude with, and approvals given during the conversation, each with where it
came from. The request only reads; nothing here changes a rule. Shapes from
DevTools/permission_rules_probe.py.
"""

import os
import unicodedata

from paths import claude_config_dir
from spoken import count_of


# In the order a reader most needs them: what runs without asking first.
BEHAVIOURS = (
    ("allow", "Allowed without asking"),
    ("ask", "Always asks first"),
    ("deny", "Never allowed"),
)

_SOURCES = {
    "userSettings": "your user settings",
    "projectSettings": "the project's shared settings",
    "localSettings": "the project's local settings",
    "flagSettings": "settings given when Claude started",
    "policySettings": "your organisation's managed settings",
    # Claudio's own start-up options are the command line here.
    "cliArg": "Claudio, when it started Claude",
    "command": "a slash command",
    "session": "an approval in this conversation",
    "toolsNarrowing": "the tools this session is limited to",
    "mcpServerPolicy": "an MCP server policy",
    "hostCredential": "the program hosting Claude",
}

_EDITABILITY = {
    "session": "Lasts for this conversation only.",
    "readonly": "Read only.",
}


def _visible(text):
    """`text` with invisible and control characters written out, as the CLI
    asks: a rule is stored verbatim and can carry characters a screen reader
    passes over in silence, so two different rules would sound the same."""
    out = []
    for ch in str(text):
        if ch != " " and unicodedata.category(ch) in ("Cc", "Cf", "Zl", "Zp",
                                                      "Zs"):
            out.append(f"[U+{ord(ch):04X}]")
        else:
            out.append(ch)
    return "".join(out)


def settings_file(source, cwd):
    """The file a saved rule lives in, or None for a source that is not one
    of the three settings files a user edits."""
    if source == "userSettings":
        return os.path.join(claude_config_dir(), "settings.json")
    if not cwd:
        return None
    if source == "projectSettings":
        return os.path.join(cwd, ".claude", "settings.json")
    if source == "localSettings":
        return os.path.join(cwd, ".claude", "settings.local.json")
    return None


def describe_rule(rule, cwd=None):
    """One rule as a line: its plain-language reading where the CLI gives
    one, the rule as written, then where it comes from."""
    written = _visible(rule.get("rule", ""))
    reading = rule.get("description")
    if isinstance(reading, dict):
        plain = (str(reading.get("prefix") or "")
                 + _visible(reading.get("emphasis") or "")
                 + str(reading.get("suffix") or "")).strip()
        head = f"{plain}: {written}." if plain else f"{written}."
    else:
        head = f"{written}."
    source = rule.get("source", "")
    parts = [head, f"From {_SOURCES.get(source, source or 'an unknown source')}."]
    path = (settings_file(source, cwd)
            if rule.get("editability") == "persistent" else None)
    if path:
        parts.append(f"Saved in {path}.")
    elif rule.get("editability") in _EDITABILITY:
        parts.append(_EDITABILITY[rule["editability"]])
    if rule.get("notInEffect"):
        parts.append("Not in effect: your organisation allows only its own "
                     "rules.")
    return " ".join(parts)


def summary(state):
    """The first line, which is the one heard as the window opens."""
    rules = [r for r in state.get("rules") or () if isinstance(r, dict)]
    if not rules:
        return ("There are no permission rules. Claude asks before each tool "
                "the permission mode does not already allow.")
    counts = [(label, sum(1 for r in rules if r.get("behavior") == key))
              for key, label in BEHAVIOURS]
    said = ", ".join(f"{n} {label.lower()}" for label, n in counts if n)
    return f"{count_of(len(rules), 'rule')}: {said}."


def report(state):
    """The whole text of the window."""
    state = state if isinstance(state, dict) else {}
    cwd = state.get("originalCwd")
    rules = [r for r in state.get("rules") or () if isinstance(r, dict)]
    blocks = [summary(state)]
    if state.get("managedOnly"):
        blocks.append("Your organisation allows only the rules in its managed "
                      "settings. Rules from other settings files are listed, "
                      "but are not in effect.")
    for key, label in BEHAVIOURS:
        mine = [r for r in rules if r.get("behavior") == key]
        if mine:
            blocks.append("\n".join(
                [f"{label}, {len(mine)}:"]
                + [describe_rule(r, cwd) for r in mine]))
    folders = [d for d in state.get("workspaceDirectories") or ()
               if isinstance(d, dict) and d.get("path")]
    if folders:
        blocks.append("\n".join(
            [f"Other folders Claude can work in, {len(folders)}:"]
            + [f"{_visible(d['path'])}. From "
               f"{_SOURCES.get(d.get('source'), d.get('source') or 'an unknown source')}."
               for d in folders]))
    errors = [e for e in state.get("errors") or () if e]
    if errors:
        blocks.append("\n".join(
            ["These settings files could not be read, so their rules are "
             "missing from the list:"]
            + [_error_line(e) for e in errors]))
    if any(r.get("editability") == "persistent" for r in rules):
        blocks.append("A saved rule is changed by editing the settings file "
                      "it is in. Approvals for this conversation end with it.")
    return "\n\n".join(blocks)


def _error_line(error):
    if isinstance(error, dict):
        where = error.get("file") or error.get("path") or ""
        what = error.get("message") or error.get("error") or ""
        return ". ".join(str(p) for p in (where, what) if p) or str(error)
    return str(error)
