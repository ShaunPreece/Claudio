"""macOS's side of installing, finding and updating Claude Code (`updater`).

Claude Code reaches a Mac three ways:
  - native installer: Anthropic's install.sh puts a standalone `claude` in
    ~/.local/bin, and it updates itself in the background. What a fresh
    install uses.
  - Homebrew's cask (claude-code), linked into Homebrew's bin folder. It does
    not update itself.
  - npm global (@anthropic-ai/claude-code).

AN APP STARTED FROM FINDER OR THE DOCK GETS launchd's PATH, /usr/bin:/bin:
/usr/sbin:/sbin, not the one the user's shell builds, so none of these is on
it. `install_dirs` lists where they go, and `updater.refresh_path` puts them
in front.
"""

import os
import re
import shlex
import subprocess


CLI_FILE = "claude"
MANAGER = "homebrew"
# The package manager by name, for a sentence.
MANAGER_NAME = "Homebrew"
MANAGER_DESCRIPTION = "Homebrew. Claudio updates it with Homebrew."
NPM_PLATFORM_PACKAGES = ("claude-code-darwin-arm64", "claude-code-darwin-x64")
INSTALLER_TOOL = "the shell"
# A running executable can be replaced on a Mac, so no update waits for
# claude to stop.
LOCKED_WHILE_RUNNING = ()

CASK = "claude-code"
NATIVE_INSTALL_URL = "https://claude.ai/install.sh"
MANUAL_INSTALL = ("Terminal", f"curl -fsSL {NATIVE_INSTALL_URL} | bash")
# Apple silicon first, then Intel.
_BREW_BINS = ("/opt/homebrew/bin", "/usr/local/bin")


def _applescript_text(text):
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def open_claude_terminal(cwd, command):
    """A new Terminal window running `command`, which stays open after
    Claude exits, and Terminal brought to the front for VoiceOver to follow."""
    line = command if not cwd else f"cd {shlex.quote(cwd)} && {command}"
    script = (f'tell application "Terminal"\n'
              f'  do script {_applescript_text(line)}\n'
              f'  activate\n'
              f'end tell')
    try:
        result = subprocess.run(["osascript", "-e", script],
                                capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return False
    return result.returncode == 0


# ---- running processes ------------------------------------------------------

def snapshot_processes():
    """`ps`, whose comm column is the executable's path; the name is its last
    part, lowercased as Windows' is."""
    try:
        result = subprocess.run(["ps", "-axo", "pid=,ppid=,comm="],
                                capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return []
    procs = []
    for line in result.stdout.splitlines():
        parts = line.split(None, 2)
        if len(parts) == 3 and parts[0].isdigit() and parts[1].isdigit():
            procs.append((int(parts[0]), int(parts[1]),
                          os.path.basename(parts[2].strip()).lower()))
    return procs


def terminate_pids(pids):
    import signal

    for pid in pids:
        try:
            os.kill(int(pid), signal.SIGKILL)
        except (OSError, ValueError):
            pass


# ---- finding the executable -------------------------------------------------

def shell_wrapped(cmd):
    """Every install's `claude` and npm's `npm` are executables or scripts
    with a shebang, which start directly."""
    return cmd


# A placeholder left by an npm install whose postinstall did not run is a few
# kilobytes; the real executable is far larger.
MIN_EXE_BYTES = 64 * 1024


def looks_like_real_exe(path):
    if not path or not os.access(path, os.X_OK):
        return False
    try:
        return os.path.getsize(os.path.realpath(path)) >= MIN_EXE_BYTES
    except OSError:
        return False


def is_shim_path(path):
    return False


def npm_default_root():
    return None


def npm_prefix_of(path):
    """The npm prefix whose global launchers include `path`: they sit in its
    bin folder. `path` as found, never the package file it links to."""
    return os.path.dirname(os.path.dirname(path))


def path_matches():
    found = []
    seen = set()
    for directory in os.environ.get("PATH", "").split(os.pathsep):
        if not directory:
            continue
        candidate = os.path.join(directory, CLI_FILE)
        if candidate in seen:
            continue
        seen.add(candidate)
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            found.append(candidate)
    return found


def install_dirs(native):
    return [native, *_BREW_BINS]


def manager_owns(path):
    """Whether `path` is Homebrew's Claude Code: its cask. Not anything under
    Homebrew's folder, where a Claude Code installed with npm lives too when
    Node came from Homebrew."""
    return "/caskroom/" in os.path.realpath(path).lower()


# The login profile each shell reads, Terminal starting a login shell. zsh's
# is where Homebrew puts its own PATH line.
_PROFILES = {"zsh": ".zprofile", "bash": ".bash_profile"}


def _login_shell():
    """The user's shell by name, from the account rather than $SHELL, which an
    app started from Finder may not have."""
    import pwd

    try:
        return os.path.basename(pwd.getpwuid(os.getuid()).pw_shell)
    except (KeyError, OSError):
        return os.path.basename(os.environ.get("SHELL", ""))


def add_to_user_path(directory):
    """A line in the login shell's profile, so `claude` works in Terminal:
    install.sh only warns that ~/.local/bin is not on the shell's PATH (seen
    with 2.1.332). This app's own PATH comes from launchd and is repaired by
    `updater.refresh_path` instead. Written once: a profile that already
    names the folder is left alone, and a shell other than zsh or bash is
    not guessed at.

    Read and added to as bytes: the shell reads a profile in any encoding,
    so one that is not UTF-8 is not a broken one."""
    profile = _PROFILES.get(_login_shell())
    if not directory or profile is None:
        return False
    home = os.path.expanduser("~")
    path = os.path.join(home, profile)
    named = directory
    if directory == home or directory.startswith(home + os.sep):
        named = "$HOME" + directory[len(home):]
    try:
        with open(path, "rb") as f:
            existing = f.read()
    except FileNotFoundError:
        existing = b""
    except OSError:
        return False
    if os.fsencode(directory) in existing or os.fsencode(named) in existing:
        return False
    line = f'export PATH="{named}:$PATH"'
    # A blank line after any lines already there, and the last of those
    # ended first.
    lead = ("" if not existing else
            "\n" if existing.endswith(b"\n") else "\n\n")
    try:
        with open(path, "ab") as f:
            f.write(os.fsencode(
                f"{lead}# Claude Code, added by Claudio\n{line}\n"))
    except OSError:
        return False
    return True


# ---- installing and updating ------------------------------------------------

def install_command():
    """The documented `curl ... | bash`, with pipefail so a failed download
    fails the install rather than running an empty script."""
    return ["/bin/bash", "-o", "pipefail", "-c",
            f"curl -fsSL {NATIVE_INSTALL_URL} | bash"]


def _brew():
    for folder in _BREW_BINS:
        path = os.path.join(folder, "brew")
        if os.path.isfile(path):
            return path
    return "brew"


def manager_check(run):
    """`brew outdated --cask` names the newer version when there is one, and
    nothing when the cask is current. THE EXIT CODE IS NOT THE ANSWER: brew
    exits 1 when a cask it was asked about by name is outdated, so a failed
    run is known by its having printed no list of casks."""
    import json

    try:
        result = run([_brew(), "outdated", "--cask", "--greedy", "--json=v2",
                      CASK], timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    try:
        casks = json.loads(result.stdout)["casks"]
    except (ValueError, KeyError, TypeError):
        return None
    for cask in casks:
        if cask.get("name") == CASK and cask.get("current_version"):
            return cask["current_version"]
    return ""


def manager_remove_command():
    return [_brew(), "uninstall", "--cask", CASK]


def manager_update_command():
    return [_brew(), "upgrade", "--cask", CASK]


# ---- the saved login --------------------------------------------------------

# Claude Code keeps its login in the login keychain under this service name.
_LOGIN_SERVICE = "Claude Code-credentials"
# The item's modification time in `security`'s attribute listing, as
#     "mdat"<timedate>=0x3230...  "20261214001603Z\000"
_MODIFIED = re.compile(r'"mdat"<timedate>=\S*\s+"([^"\\]+)')


def stored_login_signature():
    """When Claude Code's keychain item was last written, which changes
    whenever the login is, or None while there is none. Reads the item's
    attributes alone: without -g or -w, `security` prints no secret and asks
    for no permission."""
    try:
        result = subprocess.run(
            ["security", "find-generic-password", "-s", _LOGIN_SERVICE],
            capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    if result.returncode != 0:
        return None
    found = _MODIFIED.search(result.stdout + result.stderr)
    return found.group(1) if found else None
