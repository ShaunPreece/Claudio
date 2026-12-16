"""Every module that picks a platform's half takes the same names from
Windows' and from macOS's, and each half defines them. Read from the source,
never imported, so a Mac half is checked on Windows and the other way round.
"""

import ast
from pathlib import Path

import pytest

from helpers import project_sources


PROJECT = Path(__file__).resolve().parent.parent / "Project"
HALVES = ("win", "mac")


def _branch(test):
    """"win32" or "darwin" for an `if sys.platform == "..."` test, else None."""
    if (isinstance(test, ast.Compare) and isinstance(test.left, ast.Attribute)
            and test.left.attr == "platform" and len(test.comparators) == 1
            and isinstance(test.comparators[0], ast.Constant)):
        return test.comparators[0].value
    return None


def platform_imports(tree):
    """{platform: {name used here: (module, name there)}} from the module's
    top-level `if sys.platform == ...` chain."""
    found = {}
    for node in tree.body:
        while isinstance(node, ast.If):
            platform = _branch(node.test)
            if platform is None:
                break
            names = found.setdefault(platform, {})
            for stmt in node.body:
                if isinstance(stmt, ast.ImportFrom):
                    for alias in stmt.names:
                        names[alias.asname or alias.name] = (stmt.module, alias.name)
            rest = node.orelse
            node = rest[0] if len(rest) == 1 and isinstance(rest[0], ast.If) else None
    return found


def defined(module):
    path = PROJECT.joinpath(*module.split(".")).with_suffix(".py")
    names = set()
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            names.update(t.id for t in node.targets if isinstance(t, ast.Name))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            names.update((a.asname or a.name).split(".")[0] for a in node.names)
    return names


def _choosers():
    for source in project_sources():
        rel = source.path
        if rel.parts[0] in HALVES:
            continue
        imports = platform_imports(source.tree)
        if any(module.startswith("win.")
               for module, _name in imports.get("win32", {}).values()):
            yield rel.as_posix(), imports


CHOOSERS = dict(_choosers())

# Choosers whose Mac half is not written yet, each kept out of the Mac app by
# `features`. Strict, so the allowance must go once the half is written.
UNWRITTEN_ON_MAC = set()


def _choosers_marked():
    return [pytest.param(rel, marks=pytest.mark.xfail(
                strict=True, reason="no macOS half yet"))
            if rel in UNWRITTEN_ON_MAC else rel
            for rel in sorted(CHOOSERS)]


def test_the_platform_modules_are_found():
    assert len(CHOOSERS) >= 3
    assert UNWRITTEN_ON_MAC <= set(CHOOSERS)  # noqa: SIM300 - a subset test


@pytest.mark.parametrize("rel", _choosers_marked())
def test_both_halves_supply_the_same_names(rel):
    imports = CHOOSERS[rel]
    assert sorted(imports.get("darwin", {})) == sorted(imports["win32"])


@pytest.mark.parametrize("rel", sorted(CHOOSERS))
def test_every_name_is_defined(rel):
    for platform in ("win32", "darwin"):
        missing = [f"{module}.{name}"
                   for module, name in CHOOSERS[rel].get(platform, {}).values()
                   if name not in defined(module)]
        assert missing == [], platform


@pytest.mark.parametrize("half,other", [("mac", "win"), ("win", "mac")])
def test_a_half_takes_nothing_from_the_other(half, other):
    for path in sorted(PROJECT.joinpath(half).rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        assert f"from {other} import" not in text, path.name
        assert f"from {other}." not in text, path.name
        assert f"import {other}." not in text, path.name
