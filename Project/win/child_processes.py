"""Windows' rules for the programs Claudio starts (`child_processes`)."""

import os
import subprocess
import sys


LOAD_LIBRARY_SEARCH_DEFAULT_DIRS = 0x00001000

NO_WINDOW = {"creationflags": subprocess.CREATE_NO_WINDOW}
DETACHED = {"creationflags": (subprocess.DETACHED_PROCESS
                              | subprocess.CREATE_NEW_PROCESS_GROUP)}


def kill_tree(pid):
    """taskkill's /T, because the CLI may have children of its own."""
    try:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(pid)],
                       capture_output=True, **NO_WINDOW)
    except OSError:
        pass


def hide_child_consoles():
    """The Agent SDK starts claude.exe with anyio.open_process and no window
    flag, so Windows gives the console program a window of its own, a stray
    "Claude" in Alt+Tab. The SDK has no option for it, so anyio.open_process
    is wrapped to add CREATE_NO_WINDOW."""
    import anyio

    original = anyio.open_process
    if getattr(original, "_hides_console", False):
        return  # already patched

    async def open_process_no_window(*args, **kwargs):
        kwargs["creationflags"] = kwargs.get("creationflags", 0) | subprocess.CREATE_NO_WINDOW
        return await original(*args, **kwargs)

    open_process_no_window._hides_console = True
    anyio.open_process = open_process_no_window


def stop_bundle_leaking_to_children():
    """Keep the frozen app's _internal folder out of every child process.

    PyInstaller's bootloader calls SetDllDirectoryW(_internal), and the pywin32
    and wx runtime hooks put _internal subfolders on PATH. Child processes
    inherit both, so a Python program started from a Claudio session loads
    Claudio's MSVCP140.dll instead of its own, and holds it open. The installer
    then cannot replace that file, and the process has no window for Restart
    Manager to close, so the update fails naming "python".

    Claudio still needs those folders for its own DLL loads by bare name.
    AddDllDirectory is per-process and NOT inherited, so the folders
    move there, and SetDefaultDllDirectories makes bare-name LoadLibrary calls
    search them. That search also drops PATH and the current folder for
    Claudio's own process, which loads nothing from either: every DLL it needs
    is bundled or in System32.

    Must run before any window is built and before claude.exe starts. Frozen
    builds only: a dev run has no bundle to leak."""
    if not getattr(sys, "frozen", False):
        return
    bundle = getattr(sys, "_MEIPASS", None)
    if not bundle:
        return

    import ctypes

    kernel32 = ctypes.windll.kernel32
    prefix = os.path.normcase(os.path.abspath(bundle))

    def in_bundle(entry):
        path = os.path.normcase(os.path.abspath(entry))
        return path == prefix or path.startswith(prefix + os.sep)

    entries = [e for e in os.environ.get("PATH", "").split(os.pathsep) if e]
    bundle_dirs = [e for e in entries if in_bundle(e)]

    # If the process-wide search order cannot be set, the inherited directory
    # is the only thing finding the bundle's DLLs: leave everything as it is.
    if not kernel32.SetDefaultDllDirectories(LOAD_LIBRARY_SEARCH_DEFAULT_DIRS):
        return
    for directory in [bundle, *bundle_dirs]:
        if os.path.isdir(directory):
            os.add_dll_directory(directory)
    kernel32.SetDllDirectoryW(None)
    os.environ["PATH"] = os.pathsep.join(e for e in entries if not in_bundle(e))
