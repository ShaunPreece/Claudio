"""Windows' side of installing, finding and updating Claude Code (`updater`).

Claude Code reaches a Windows machine three ways:
  - native installer: Anthropic's install.ps1 puts a standalone claude.exe in
    %USERPROFILE%\\.local\\bin. No Node.js, no admin, and it updates itself in
    the background. This is what a fresh install uses.
  - npm global (@anthropic-ai/claude-code): a claude.cmd / claude.ps1 shim.
    Existing npm installs are updated in place rather than migrated.
  - winget (Anthropic.ClaudeCode): a real claude.exe under the WinGet tree.
    Never chosen for a fresh install: winget lags releases and does not
    update itself.

Two npm traps:
  (1) CreateProcess only auto-runs .exe, so a bare ["claude", ...] or
      ["npm", ...] cannot find a .cmd shim. Every probe goes through
      `shell_wrapped`.
  (2) A live SDK session cannot run through a .cmd shim: the streaming
      handshake does not survive the extra cmd.exe hop. `updater` hands the
      SDK the real .exe behind the shim.
npm's claude.ps1, which PowerShell's execution policy can block, is never
reached: cmd.exe runs a .ps1 only if .PS1 is added to PATHEXT, and even then
through the file's open verb, which is Notepad, not PowerShell.
"""

import ctypes
import hashlib
import os
import subprocess
import winreg
from ctypes import wintypes

from applog import log as _applog
from paths import claude_config_dir


CLI_FILE = "claude.exe"
# The install method named after this system's own package manager.
MANAGER = "winget"
# The package manager by name, for a sentence.
MANAGER_NAME = "winget"
MANAGER_DESCRIPTION = "winget. Claudio updates it with winget."
# npm's per-platform packages, which hold the real executable.
NPM_PLATFORM_PACKAGES = ("claude-code-win32-x64", "claude-code-win32-arm64")
INSTALLER_TOOL = "Windows PowerShell"
# The install methods whose update fails while any claude.exe runs: they
# overwrite it in place, and Windows locks a running executable. The native
# updater renames the running exe and installs beside it instead.
LOCKED_WHILE_RUNNING = ("winget", "npm")

WINGET_ID = "Anthropic.ClaudeCode"
NATIVE_INSTALL_URL = "https://claude.ai/install.ps1"
# Installing by hand: the app a person types it into, and what to type.
MANUAL_INSTALL = ("PowerShell", f"irm {NATIVE_INSTALL_URL} | iex")

# ShellExecuteW returns a small error code, not a handle, on failure: anything
# above 32 is success.
SW_SHOWNORMAL = 1
_SHELL_EXECUTE_MIN_SUCCESS = 32


def _log(line):
    _applog(line, name="updater")


# Private instances, so these signatures reach no other module's calls.
_shell32 = ctypes.WinDLL("shell32")
_shell32.ShellExecuteW.restype = ctypes.c_void_p
_shell32.ShellExecuteW.argtypes = [
    wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR,
    wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_int,
]


def open_claude_terminal(cwd, command):
    """`cmd /k` keeps the window and any error text up after Claude exits."""
    # MUST be ShellExecuteW, NOT subprocess.Popen. Claudio is a windowed process
    # with no standard handles, so CPython's Popen passes the child dummy pipes
    # under STARTF_USESTDHANDLES (Lib/subprocess.py, the `if p2cread is None`
    # branches). CREATE_NEW_CONSOLE still draws a normal-looking window, but
    # stdin and stdout are dead pipes rather than CONIN$/CONOUT$, Claude Code's
    # isTTY test fails, and login drops to the paste-a-code fallback instead of
    # opening a browser. ShellExecuteW starts the program as a double click
    # does, with genuine console handles, and may take the foreground, which the
    # screen reader needs to follow the window.
    try:
        result = _shell32.ShellExecuteW(
            None, "open", "cmd.exe", f"/k {command}", cwd or None,
            SW_SHOWNORMAL)
    except (OSError, ValueError) as exc:
        _log(f"no terminal for {command!r}: {exc}")
        return False
    return bool(result) and result > _SHELL_EXECUTE_MIN_SUCCESS


# ---- running processes ------------------------------------------------------

TH32CS_SNAPPROCESS = 0x00000002
PROCESS_TERMINATE = 0x0001
_INVALID_HANDLE = ctypes.c_void_p(-1).value


class _PROCESSENTRY32(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.POINTER(ctypes.c_ulong)),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", ctypes.c_char * 260),
    ]


_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
_kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
_kernel32.Process32First.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32)]
_kernel32.Process32Next.argtypes = [wintypes.HANDLE, ctypes.POINTER(_PROCESSENTRY32)]
_kernel32.OpenProcess.restype = wintypes.HANDLE
_kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_kernel32.TerminateProcess.argtypes = [wintypes.HANDLE, wintypes.UINT]
_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]


def snapshot_processes():
    """Every process as (pid, parent pid, lower-case exe name). An empty list
    when Windows will not take the snapshot, which is logged: callers then
    see no claude.exe running."""
    snap = _kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snap or snap == _INVALID_HANDLE:
        _log(f"no process snapshot ({ctypes.get_last_error()})")
        return []
    procs = []
    try:
        entry = _PROCESSENTRY32()
        entry.dwSize = ctypes.sizeof(_PROCESSENTRY32)
        if not _kernel32.Process32First(snap, ctypes.byref(entry)):
            _log(f"process snapshot unreadable "
                f"({ctypes.get_last_error()})")
            return []
        while True:
            name = entry.szExeFile.decode("ascii", "ignore").lower()
            procs.append(
                (entry.th32ProcessID, entry.th32ParentProcessID, name)
            )
            if not _kernel32.Process32Next(snap, ctypes.byref(entry)):
                break
    finally:
        _kernel32.CloseHandle(snap)
    return procs


def terminate_pids(pids):
    """End each process. One that cannot be ended is logged and the rest are
    still tried."""
    for pid in pids:
        handle = _kernel32.OpenProcess(PROCESS_TERMINATE, False, int(pid))
        if not handle:
            _log(f"could not open process {pid} to end it "
                f"({ctypes.get_last_error()})")
            continue
        try:
            if not _kernel32.TerminateProcess(handle, 1):
                _log(f"process {pid} would not end "
                    f"({ctypes.get_last_error()})")
        finally:
            _kernel32.CloseHandle(handle)


# ---- finding the executable -------------------------------------------------

def shell_wrapped(cmd):
    """Through `cmd /c`, which honours PATHEXT and so finds npm's claude.cmd
    and npm.cmd (trap 1)."""
    return ["cmd", "/c", *cmd]


# Smallest plausible size for a real claude.exe. The npm tarball's
# bin/claude.exe is a stub under 50 KB that Windows refuses to run, replaced by
# the real ~265 MB binary in postinstall. If postinstall is skipped
# (--ignore-scripts) or fails, the stub sits at a plausible path; this floor
# rejects it without risking a legitimately small launcher.
MIN_EXE_BYTES = 64 * 1024


def looks_like_real_exe(path):
    if not path or not path.lower().endswith(".exe"):
        return False
    try:
        return os.path.getsize(path) >= MIN_EXE_BYTES
    except OSError:
        return False  # missing, or unreadable, which is equally unusable


def is_shim_path(path):
    return (path or "").lower().endswith((".cmd", ".bat", ".ps1"))


def npm_default_root():
    appdata = os.environ.get("APPDATA")
    return os.path.join(appdata, "npm", "node_modules") if appdata else None


def npm_prefix_of(path):
    """The npm prefix whose global launchers include `path`: they sit in the
    prefix itself."""
    return os.path.dirname(path)


def path_matches():
    """`where claude`, computed in-process: each PATH folder in turn, trying
    each PATHEXT extension."""
    exts = [
        e for e in os.environ.get("PATHEXT", ".EXE;.CMD;.BAT").split(os.pathsep)
        if e.strip()
    ]
    found = []
    seen = set()
    for directory in os.environ.get("PATH", "").split(os.pathsep):
        directory = directory.strip().strip('"')
        if not directory:
            continue
        for ext in exts:
            candidate = os.path.join(directory, "claude" + ext.strip().lower())
            key = candidate.lower()
            if key in seen:
                continue
            seen.add(key)
            if os.path.isfile(candidate):
                found.append(candidate)
    return found


def install_dirs(native):
    """The native folder, then winget's Links. Links can be empty after a good
    winget install: each entry is a symlink, which needs admin or Developer
    Mode, and winget reports "Command line alias added" and exits 0 when it
    failed. The repair for that is the package's own folder on the user
    PATH, which nothing here does."""
    dirs = [native]
    local = os.environ.get("LOCALAPPDATA")
    if local:
        dirs.append(os.path.join(local, "Microsoft", "WinGet", "Links"))
    return dirs


def manager_owns(path):
    return "winget" in path.lower()


# ---- the PERSISTENT user PATH -------------------------------------------------
#
# Anthropic's native installer puts claude.exe in %USERPROFILE%\.local\bin and
# does NOT add that folder to the user PATH: it prints a warning to a hidden
# console and exits 0 (upstream issues 21365 and 42337, closed "not planned").
# Without a persistent entry, shutil.which("claude") stays empty and the app
# offers the install again on every launch. Writing the entry also fixes the
# user's own terminal.

# WM_SETTINGCHANGE broadcast, as sent by the System Properties dialog.
_HWND_BROADCAST = 0xFFFF
_WM_SETTINGCHANGE = 0x001A
_SMTO_ABORTIFHUNG = 0x0002

_user32 = ctypes.WinDLL("user32", use_last_error=True)
_user32.SendMessageTimeoutW.argtypes = [
    wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPCWSTR,
    wintypes.UINT, wintypes.UINT, ctypes.POINTER(wintypes.DWORD),
]
_user32.SendMessageTimeoutW.restype = ctypes.c_ssize_t


def _broadcast_environment_change():
    """Broadcast WM_SETTINGCHANGE "Environment" so Explorer re-reads the
    registry. Without it Explorer hands every program it launches the
    environment it started with, until the next sign-out.

    SendMessageTimeout, because one hung top-level window would block
    SendMessage, and with it startup, indefinitely. Failure costs only a
    sign-out, so it is logged, not raised."""
    result = wintypes.DWORD()
    if not _user32.SendMessageTimeoutW(
            _HWND_BROADCAST, _WM_SETTINGCHANGE, 0, "Environment",
            _SMTO_ABORTIFHUNG, 1000, ctypes.byref(result)):
        _log(f"broadcasting the PATH change failed "
             f"({ctypes.get_last_error()})")


def add_to_user_path(directory):
    if not directory:
        return False
    target = os.path.normcase(os.path.normpath(directory)).rstrip("\\")
    try:
        # HKCU\Environment, never os.environ["PATH"], which is the system and
        # user values MERGED: writing it back would copy the whole machine PATH
        # into this account permanently. Not setx either, which silently
        # truncates PATH at 1024 characters.
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, "Environment", 0,
            winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE,
        ) as key:
            try:
                raw, kind = winreg.QueryValueEx(key, "Path")
            except FileNotFoundError:
                raw, kind = "", winreg.REG_EXPAND_SZ
            if kind not in (winreg.REG_SZ, winreg.REG_EXPAND_SZ):
                return False  # something unexpected lives here; do not touch it

            # QueryValueEx does not expand REG_EXPAND_SZ, so the user's
            # %VAR% entries survive untouched. They are expanded only for this
            # duplicate check, and the value kind is preserved on write.
            for entry in (e for e in (raw or "").split(";") if e):
                expanded = os.path.expandvars(entry)
                if os.path.normcase(os.path.normpath(expanded)).rstrip("\\") == target:
                    return False  # already there

            # Stored literally, not as %USERPROFILE%\.local\bin: in a plain
            # REG_SZ value a %VAR% entry is never expanded.
            raw = (raw or "").rstrip(";")
            new = directory if not raw else raw + ";" + directory
            winreg.SetValueEx(key, "Path", 0, kind, new)
    except OSError:
        return False

    _broadcast_environment_change()
    return True


# ---- installing and updating ------------------------------------------------

# The documented `irm | iex` in two steps, so a failed download, the usual
# failure, reports only its message. Left to PowerShell, it is a block of
# position markers, the command underlined and category names, wrapped at the
# console width, with the message on the first line and so the first line cut
# when only the end of the output is shown.
_NATIVE_INSTALL_SCRIPT = (
    f"try {{ $script = Invoke-RestMethod {NATIVE_INSTALL_URL} "
    "-ErrorAction Stop } catch { "
    "[Console]::Error.WriteLine($_.Exception.Message); exit 1 }; "
    "Invoke-Expression $script"
)


def install_command():
    """The documented `irm <url> | iex`, in a non-interactive PowerShell with
    -ExecutionPolicy Bypass so the machine's policy cannot block the
    downloaded script."""
    return ["powershell", "-NoProfile", "-NonInteractive",
            "-ExecutionPolicy", "Bypass", "-Command", _NATIVE_INSTALL_SCRIPT]


def manager_check(run):
    """Parse `winget list`: the columns after the package Id are Version, then
    optionally Available, then Source. Three tokens means an update exists, two
    means it is current.

    A run that never mentions the package is unknown, not current. winget
    reporting nothing is not winget reporting no update."""
    try:
        result = run(
            ["winget", "list", "--id", WINGET_ID, "-e", "--disable-interactivity"],
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return None

    for line in (result.stdout or "").splitlines():
        if WINGET_ID in line:
            after = line.split(WINGET_ID, 1)[1].split()
            return after[1] if len(after) >= 3 else ""
    return None


def manager_remove_command():
    return ["winget", "uninstall", "--id", WINGET_ID, "-e", "--silent",
            "--accept-source-agreements", "--disable-interactivity"]


def manager_update_command():
    return ["winget", "upgrade", "--id", WINGET_ID, "-e", "--silent",
            "--accept-package-agreements", "--accept-source-agreements",
            "--disable-interactivity"]


# ---- the saved login --------------------------------------------------------

def stored_login_signature():
    """A hash of Claude Code's credentials file, which changes whenever the
    login is written, or None while there is no file."""
    path = os.path.join(claude_config_dir(), ".credentials.json")
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return None
