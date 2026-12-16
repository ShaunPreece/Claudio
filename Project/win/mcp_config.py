"""Windows' command lines for stdio MCP servers (`mcp_config`)."""

import ctypes
import shutil


def split_command(line):
    """Split as Windows programs split their own (CommandLineToArgvW), so
    quotes around a path with spaces work as they do in a terminal."""
    if not line.strip():
        return []
    count = ctypes.c_int()
    shell32 = ctypes.windll.shell32
    shell32.CommandLineToArgvW.restype = ctypes.POINTER(ctypes.c_wchar_p)
    argv = shell32.CommandLineToArgvW(ctypes.c_wchar_p(line),
                                      ctypes.byref(count))
    if not argv:
        raise ctypes.WinError()
    try:
        return [argv[i] for i in range(count.value)]
    finally:
        ctypes.windll.kernel32.LocalFree(argv)


def launchable(argv):
    """`argv` through `cmd /c` when its program is a batch file (npx, uvx
    installed by npm, anything .cmd or .bat). Claude Code starts the program
    itself, and Windows cannot start a batch file directly, so the server
    would only time out."""
    if not argv:
        return argv
    found = shutil.which(argv[0]) or argv[0]
    if found.lower().endswith((".cmd", ".bat")):
        return ["cmd", "/c", *argv]
    return argv
