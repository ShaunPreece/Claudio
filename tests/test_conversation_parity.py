"""The Windows and Mac conversations offer the same public methods, with the
same arguments, so a method added to one cannot be forgotten on the other.
Read from the source, never imported: each class needs its own system."""

import ast
from pathlib import Path


UI = Path(__file__).resolve().parent.parent / "Project" / "ui"


def public_methods(file, name):
    """{method: its arguments as written} for class `name` in `file`."""
    tree = ast.parse((UI / file).read_text(encoding="utf-8"))
    cls = next(node for node in tree.body
               if isinstance(node, ast.ClassDef) and node.name == name)
    return {node.name: ast.unparse(node.args) for node in cls.body
            if isinstance(node, ast.FunctionDef)
            and (node.name == "__init__" or not node.name.startswith("_"))}


def test_both_conversations_have_the_same_public_methods():
    assert (public_methods("web_transcript.py", "WebTranscript")
            == public_methods("native_transcript.py", "NativeTranscript"))
