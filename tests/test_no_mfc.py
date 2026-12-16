"""No code that ships imports a pywin32 module built on MFC.

`win32ui` and the modules beside it in pywin32's `pythonwin` folder load
mfc140u.dll, which the Visual C++ Redistributable installs into System32.
PyInstaller treats System32 as Windows and leaves it out of the bundle, so on
a PC without the x64 redistributable (a fresh install, or ARM64 running the app
emulated) the import fails and the app cannot start.
"""

import ast

from helpers import project_sources


# Every extension in pywin32's pythonwin folder links against MFC.
_MFC_MODULES = {"win32ui", "win32uiole", "dde"}


def _imported(tree):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name.split(".")[0]
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            yield node.module.split(".")[0]


def test_nothing_shipped_imports_mfc():
    offenders = []
    for source in project_sources():
        found = _MFC_MODULES.intersection(_imported(source.tree))
        if found:
            offenders.append(f"{source.path}: {sorted(found)}")
    assert not offenders, offenders
