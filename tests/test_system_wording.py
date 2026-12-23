"""No Windows-only wording in a string the Mac can show or speak.

Shared code names the system's things through `system_names`, or through the
system's own half (`win/`, `mac/`), so a sentence written on Windows does not
reach a Mac user saying "PC" or "File Explorer". Read from the source, so it
runs on both systems. Docstrings and the unsupported-system ImportError are
not shown to anyone and are skipped.
"""

import ast
import re

from helpers import project_sources


# Windows-only code: its strings are never on a Mac.
WINDOWS_ONLY = ("win/",)

WORDS = re.compile(
    r"\b(PCs?|Windows|File Explorer|notification area|local app data|AppData|"
    r"Alt\+|Alt F4|NVDA|JAWS|Narrator|[Cc]ontrol [Ss]hift|Control\+|Control [A-Z]\b|"
    r"Quick access|Start menu|taskbar|winget)")

# (file, word): why the Mac never shows it.
ALLOWED = {
    ("system_names.py", "*"): "the Windows names themselves",
    ("ui/native_transcript.py", "Narrator"): "Windows' conversation class",
    ("ui/native_transcript.py", "JAWS"): "Windows' conversation class",
    ("ui/user_guide_dialog.py", "*"): "lines marked per system (for_system)",
    ("ui/claude_updates.py", "Windows"):
        "only with updater.LOCKED_WHILE_RUNNING, empty on a Mac",
    ("ui/feature_switches.py", "Narrator"):
        "only with features.ASSISTANT_THROUGH_READER, off on a Mac",

    ("voice/keys.py", "Windows"): "a modifier's Windows name, beside the Mac's",
    ("selfdrive/doctrine.py", "NVDA"): "Windows' reader paragraphs, Windows only",
    ("selfdrive/doctrine.py", "JAWS"): "Windows' reader paragraphs, Windows only",
    ("selfdrive/doctrine.py", "Narrator"):
        "Windows' reader paragraphs, Windows only",
    ("selfdrive/guide.py", "*"): "each system's words, chosen by system",
    ("voice/service.py", "NVDA"): "a word the recogniser is told to expect",
}


def _hidden(tree):
    """The ids of the string constants nobody sees: docstrings and the
    messages of a raised ImportError."""
    hidden = set()
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if (isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef,
                              ast.AsyncFunctionDef))
                and body and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)):
            hidden.add(id(body[0].value))
        if (isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call)
                and getattr(node.exc.func, "id", None) == "ImportError"):
            hidden.update(id(n) for n in ast.walk(node.exc))
    return hidden


def shown_wording():
    """Each Windows word in a string shared code can show or speak, as
    (file, word, line), allowed or not."""
    for source in project_sources():
        rel = source.path.as_posix()
        if rel.startswith(WINDOWS_ONLY):
            continue
        hidden = _hidden(source.tree)
        for node in ast.walk(source.tree):
            if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                    and id(node) not in hidden):
                for match in WORDS.finditer(node.value):
                    yield rel, match.group(0), node.lineno


def test_no_windows_wording_in_shared_strings():
    found = [f"{rel}:{line}: {word}"
             for rel, word, line in shown_wording()
             if (rel, word) not in ALLOWED and (rel, "*") not in ALLOWED]
    assert found == []


def test_every_allowance_is_still_needed():
    """An allowance whose word has gone from the shown strings hides the next
    one written there. Comments and docstrings naming the word do not count."""
    used = set()
    for rel, word, _line in shown_wording():
        used.update({(rel, word), (rel, "*")} & set(ALLOWED))
    assert set(ALLOWED) - used == set()
