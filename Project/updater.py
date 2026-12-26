import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import typing

from applog import log
from child_processes import NO_WINDOW, kill_tree


if sys.platform == "win32":
    from win.updater import (
        CLI_FILE,
        INSTALLER_TOOL,
        LOCKED_WHILE_RUNNING,
        MANAGER,
        MANAGER_DESCRIPTION,
        MANAGER_NAME,
        MANUAL_INSTALL,
        NPM_PLATFORM_PACKAGES,
        add_to_user_path,
        install_command,
        install_dirs,
        is_shim_path,
        looks_like_real_exe,
        manager_check,
        manager_owns,
        manager_remove_command,
        manager_update_command,
        npm_default_root,
        npm_prefix_of,
        path_matches,
        shell_wrapped,
        snapshot_processes,
        stored_login_signature,
        terminate_pids,
    )
    from win.updater import open_claude_terminal as _open_terminal
elif sys.platform == "darwin":
    from mac.updater import (
        CLI_FILE,
        INSTALLER_TOOL,
        LOCKED_WHILE_RUNNING,
        MANAGER,
        MANAGER_DESCRIPTION,
        MANAGER_NAME,
        MANUAL_INSTALL,
        NPM_PLATFORM_PACKAGES,
        add_to_user_path,
        install_command,
        install_dirs,
        is_shim_path,
        looks_like_real_exe,
        manager_check,
        manager_owns,
        manager_remove_command,
        manager_update_command,
        npm_default_root,
        npm_prefix_of,
        path_matches,
        shell_wrapped,
        snapshot_processes,
        stored_login_signature,
        terminate_pids,
    )
    from mac.updater import open_claude_terminal as _open_terminal
else:
    raise ImportError(f"No Claude Code installer for {sys.platform}: the "
                      "Windows one is win/updater.py")


NPM_PKG = "@anthropic-ai/claude-code"


def _native_bin_dir():
    """Where the native installer puts Claude Code, on every system. Not a
    guarantee it exists yet."""
    return os.path.join(os.path.expanduser("~"), ".local", "bin")


def open_claude_terminal(cwd=None, command="claude"):
    """Open a terminal window running `command`, for signing in when the
    in-app sign-in (`login.py`) fails or the user chooses the terminal. `cwd`
    becomes its working directory.

    Returns False on any failure so the caller can fall back to written
    instructions."""
    return _open_terminal(cwd, command)

# ---- running-process inspection --------------------------------------------
#
# winget and npm update Claude by replacing claude.exe, and Windows refuses to
# delete a running .exe, so any live claude process (this window's, another
# Claudio window's, or a terminal's) fails the update with "Access is denied".
# These helpers let the caller refuse while OTHER sessions are open and confirm
# this window's own Claude has exited before updating. A failed system call
# degrades to an empty result rather than blocking the user.

def _descendant_pids(root_pid, procs):
    """Set of pids that are root_pid or descend from it (children, grandchildren
    ...), given a snapshot from snapshot_processes."""
    children = {}
    for pid, ppid, _ in procs:
        children.setdefault(ppid, []).append(pid)
    seen = set()
    stack = [root_pid]
    while stack:
        pid = stack.pop()
        if pid in seen:
            continue
        seen.add(pid)
        stack.extend(children.get(pid, ()))
    return seen


def own_claude_pids(owner_pid):
    """claude.exe pids belonging to owner_pid's process tree (this window's
    Claude), so the caller can wait for exactly those to exit."""
    procs = snapshot_processes()
    tree = _descendant_pids(owner_pid, procs)
    return [
        pid for (pid, _ppid, name) in procs
        if name == CLI_FILE and pid in tree
    ]


def other_claude_count(owner_pids):
    """How many claude.exe processes are running outside the process trees of
    owner_pids: the Claudio windows that can be asked to pause. What is left
    is a terminal `claude` or a window that did not answer, and each one locks
    the file winget must replace."""
    procs = snapshot_processes()
    tree = set()
    for owner in owner_pids:
        tree |= _descendant_pids(owner, procs)
    return sum(
        1 for (pid, _ppid, name) in procs
        if name == CLI_FILE and pid not in tree
    )


def wait_for_pids_exit(pids, timeout=10.0, interval=0.25):
    """Block until none of pids is alive, or timeout elapses. Returns the list
    of pids still alive at the end (empty means they all exited)."""
    remaining = set(pids)
    if not remaining:
        return []
    deadline = time.monotonic() + timeout
    while remaining and time.monotonic() < deadline:
        alive = {p for (p, _ppid, _name) in snapshot_processes()}
        remaining = {p for p in remaining if p in alive}
        if not remaining:
            break
        time.sleep(interval)
    return list(remaining)


def is_access_denied(output):
    """True if winget output looks like it failed because a file was in use
    (a running claude.exe), so the caller can give a targeted message."""
    text = (output or "").lower()
    return "access is denied" in text or "0x8a150003" in text


def _run(cmd, timeout=180, via_cmd=False, cwd=None):
    """Run a subprocess with no console window. via_cmd runs it as it must be
    to find npm's and Claude's launchers by name (`shell_wrapped`).

    UTF-8 is named because the default is the ANSI code page, which shows the
    CLI's UTF-8 as mojibake and raises UnicodeDecodeError on bytes cp1252
    leaves undefined (the 8F in the Cyrillic letter ya), an error no caller
    catches.

    NOT subprocess.run's timeout, which kills only the process it started and
    then waits for the pipes to close. Through cmd.exe that process is cmd,
    and the program cmd started still holds the pipes, so the wait never
    ends and the timeout hangs its caller for good. The whole tree is killed
    instead, which closes them."""
    if via_cmd:
        cmd = shell_wrapped(cmd)
    process = subprocess.Popen(
        cmd,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        encoding="utf-8",
        errors="replace",
        **NO_WINDOW,
    )
    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        kill_tree(process.pid)
        process.kill()
        # Bounded too: a process taskkill cannot end would otherwise bring
        # the same hang back. Its output is then abandoned.
        try:
            stdout, stderr = process.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            stdout = stderr = None
        raise subprocess.TimeoutExpired(cmd, timeout, stdout, stderr) from None
    return subprocess.CompletedProcess(cmd, process.returncode, stdout, stderr)


def run_cli(args, cwd=None, timeout=60):
    """`claude <args>` on the executable the SDK drives, started directly:
    through Windows' cmd.exe an & or % in an argument (a URL, a header, a
    variable) would be read as cmd's own syntax. FileNotFoundError when
    Claude Code is not installed."""
    exe = resolve_cli_exe()
    if not exe:
        raise FileNotFoundError("claude")
    return _run([exe, *args], timeout=timeout, cwd=cwd)




def is_installed():
    """True if the Claude CLI is on PATH in ANY form: shim or .exe, any
    version, any install method. Claudio must never install a second Claude
    Code over one the user already has; whether the SDK can drive it is
    resolve_cli_exe()'s problem."""
    return shutil.which("claude") is not None


# ---- finding the executable the SDK can actually drive ---------------------
#
# Through npm's claude.cmd shim on Windows the SDK's handshake never arrives, and the
# session dies on the SDK's 60 s timeout with nothing on stderr. So "is Claude
# installed" and "which file does the SDK get" are separate questions, and this
# section answers the second whatever the install method.

# Both memoised for the process, since each can cost a subprocess and neither
# changes until Claudio installs or updates Claude (see forget_detection) or
# the memoised executable is removed (resolve_cli_exe).
# The lock makes a second caller wait for the first one's answer: engines
# start on threads of their own, two at once in the background Claudio.
_resolve_lock = threading.Lock()
_resolved_cli = None
_resolve_done = False
_install_method = None
_install_method_done = False


def _doctor_reported_path():
    """Where Claude Code says it lives, or None.

    doctor's "Path:" line is the path of the RUNNING process, so even launched
    through an npm shim it names the real executable behind it, with no
    guessing at install layouts. A one-shot command, so the shim is harmless.
    """
    for line in doctor_summary():
        label, _, value = line.partition(":")
        if label.strip().lower() == "path":
            candidate = value.strip().strip('"')
            if looks_like_real_exe(candidate):
                return candidate
    return None


def _npm_global_roots():
    """Existing npm global node_modules directories, cheapest guess first."""
    roots = []
    default = npm_default_root()
    if default:
        roots.append(default)
    try:
        result = _run(["npm", "root", "-g"], timeout=30, via_cmd=True)
        lines = [line.strip() for line in (result.stdout or "").splitlines()
                 if line.strip()]
        if lines and lines[-1] not in roots:
            roots.append(lines[-1])
    except (OSError, subprocess.SubprocessError):
        pass
    return [r for r in roots if os.path.isdir(r)]


def _npm_exe_locations(root):
    """Where npm's global `root` (a node_modules folder) keeps the real
    executable. The per-platform package comes before the main package,
    whose bin/ executable is only filled in by postinstall."""
    scope = os.path.join(root, "@anthropic-ai")
    return [*(os.path.join(scope, package, CLI_FILE)
              for package in NPM_PLATFORM_PACKAGES),
            os.path.join(scope, "claude-code", "bin", CLI_FILE)]


def _beside_shim(shim):
    """The real executable of the npm install that put `shim` on PATH, or
    None. npm puts its global launchers in its prefix folder and the
    packages in node_modules beside them, so this is the same copy PATH
    runs, found with a few file checks."""
    root = os.path.join(os.path.dirname(shim), "node_modules")
    return next((path for path in _npm_exe_locations(root)
                 if looks_like_real_exe(path)), None)


def _known_exe_locations():
    """Real executable paths for the known install layouts, best first, for
    when doctor cannot answer."""
    out = [os.path.join(folder, CLI_FILE)
           for folder in install_dirs(_native_bin_dir())]
    for root in _npm_global_roots():
        out.extend(_npm_exe_locations(root))
    return out


def resolve_cli_exe():
    """The real Claude executable to hand the SDK, or None if Claude Code is not
    installed at all.

    PATH's answer if it is already a real executable (native and the
    system's package manager, at no cost), else the npm package beside
    PATH's launcher, else doctor's, else the known layouts. Doctor comes
    after the file checks because it is a program run through cmd.exe,
    which on some machines takes most of a minute or does not answer at
    all. If all fail, the shim is returned rather than None: None means "not
    installed" and would offer an install on a machine that has Claude Code,
    while the shim fails in a diagnosable way.
    """
    global _resolved_cli, _resolve_done, _install_method, _install_method_done
    with _resolve_lock:
        # A copy removed outside Claudio, such as `brew uninstall` with
        # another install still present, makes the memo point at nothing, and
        # every new session would fail to start until a restart.
        if _resolve_done and _resolved_cli and not os.path.exists(
                _resolved_cli):
            _resolve_done = False
            _install_method = None
            _install_method_done = False
        if not _resolve_done:
            _resolved_cli = _find_cli_exe()
            _resolve_done = True
        return _resolved_cli


def _find_cli_exe():
    found = shutil.which("claude")
    if not found or looks_like_real_exe(found):
        _log_found(found, "PATH")
        return found
    resolved = _beside_shim(found)
    if resolved:
        _log_found(resolved, f"the npm package beside {found}")
        return resolved
    resolved = _doctor_reported_path()
    how = "claude doctor"
    if not resolved:
        how = "a known install folder"
        for candidate in _known_exe_locations():
            if looks_like_real_exe(candidate):
                resolved = candidate
                break
    if not resolved:
        how = "nothing better than the launcher on PATH"
    _log_found(resolved or found, f"{how}, PATH having {found}")
    return resolved or found


def _log_found(path, how):
    """Which Claude Code the sessions run, and how it was found: the first
    thing to know about a machine whose sessions or sign-in misbehave."""
    log(f"{path or 'not found'}, from {how}", name="claude-code")


_DOCTOR_LABELS = (
    "package manager",
    "path",
    "config install method",
    "auto-updates",
    "auto-update channel",
    "last update attempt",
)


def doctor_summary():
    """The `_DOCTOR_LABELS` lines of `claude doctor`, or an empty list.

    Claude Code's own account of itself, including whether its built-in
    updater is active and how its last attempt went. There is no --json form,
    so the text is parsed.
    """
    try:
        result = _run(["claude", "doctor"], timeout=60, via_cmd=True)
    except (OSError, subprocess.SubprocessError):
        return []
    combined = (result.stdout or "") + "\n" + (result.stderr or "")
    out = []
    for line in combined.splitlines():
        stripped = line.strip()
        label = stripped.split(":", 1)[0].strip().lower()
        if ":" in stripped and label in _DOCTOR_LABELS:
            out.append(stripped)
    return out


def auto_updates_on(doctor):
    """Whether Claude Code's own background updater is on, from
    doctor_summary()'s lines: True, False, or None when doctor did not say.

    The "Auto-updates:" line reads "enabled", "disabled (<why>)", or
    "Managed by package manager" for a winget, Homebrew or npm install
    (DevTools/claude_update_probe.py)."""
    for line in doctor:
        label, _, value = line.partition(":")
        if label.strip().lower() != "auto-updates":
            continue
        value = value.strip().lower()
        if value.startswith("enabled"):
            return True
        if value.startswith("disabled"):
            return False
    return None


def _update_channel(doctor):
    """The release channel `claude update` follows: "stable" when doctor says
    so, otherwise "latest", Claude Code's default."""
    for line in doctor:
        label, _, value = line.partition(":")
        if label.strip().lower() == "auto-update channel":
            return "stable" if value.strip().lower() == "stable" else "latest"
    return "latest"


def installation_report(version=None, check=None):
    """A plain-text description of how Claude Code is installed on this PC,
    for a screen-reader user being helped remotely to read and copy instead
    of running `where claude` in a terminal.

    `version` and `check` are what the caller has just probed, so a report
    following an update check does not run them again: winget's check alone
    can take a minute. None for either means probe it here.
    """
    lines = ["Claude Code installation report.", ""]
    # Read once: each run costs about a second, and the method needs it too.
    doctor = doctor_summary()

    matches = path_matches()
    if not matches:
        lines.append("Claude Code was not found on the system path.")
    else:
        lines.append(f"Claudio will use: {matches[0]}")
        if len(matches) > 1:
            lines.append("")
            lines.append(
                f"There are {len(matches)} copies of Claude Code on the path. "
                "Only the first is used, and the others are listed here because "
                "a second copy can quietly decide how updates behave:"
            )
            lines.extend(f"  {p}" for p in matches[1:])

    if version is None:
        version = installed_version()
    lines.append("")
    lines.append(f"Version: {version or 'could not be read'}")

    method = detect_install_method(doctor)
    own_updates = {True: "Its own automatic updates are on. ",
                   False: "Its own automatic updates are off. "}.get(
                       auto_updates_on(doctor), "")
    native_note = (f"{own_updates}Claudio checks for updates and installs "
                   "them with claude update.")
    described = {
        "native": f"Anthropic's own installer. {native_note}",
        MANAGER: MANAGER_DESCRIPTION,
        "npm": "npm. Claudio updates it with npm.",
        "other": "not recognised, so Claudio cannot update it from here.",
        None: "unknown, because Claude Code was not found.",
    }
    lines.append(f"Installed by: {described.get(method, method)}")

    if check is None:
        check = check_for_update()
    outcome = {
        AVAILABLE: f"an update to {check.version} is available",
        CURRENT: "it is up to date",
        UNKNOWN: "could NOT be checked",
    }
    # Deliberately silent on how far a package manager trails Anthropic's
    # releases (winget, often well over ten versions). The report answers
    # whether this install is at the newest version IT can reach; a version
    # the user cannot have is noise.
    if check.status in outcome:
        lines.append(f"Update check: {outcome[check.status]}.")

    native = _native_bin_dir()
    on_path = any(p.lower().startswith(native.lower() + os.sep) for p in matches)
    state = "present" if os.path.isdir(native) else "not present"
    lines.append("")
    lines.append(
        f"Anthropic installer folder: {native} ({state}, "
        f"{'on' if on_path else 'NOT on'} the path)."
    )

    if doctor:
        lines.append("")
        lines.append("What Claude Code says about itself:")
        lines.extend(f"  {line}" for line in doctor)
    return "\n".join(lines)


def refresh_path():
    """Make a freshly installed Claude findable without an app restart.

    An installer updates the persistent user PATH, not the one this process
    inherited. The existing install folders (`install_dirs`) are moved to the
    FRONT of PATH, native first, even if already present further back.

    Returns True if at least one install folder is now at the front."""
    # The ordering is the point: a real executable must win the lookup over
    # npm's claude.cmd (see "finding the executable the SDK can actually
    # drive"). Appending, or leaving a folder ranked below npm's, keeps the
    # shim in charge and makes a successful install look like it changed
    # nothing.
    present = [d for d in install_dirs(_native_bin_dir()) if os.path.isdir(d)]
    if not present:
        return False

    def _norm(p):
        return os.path.normcase(os.path.normpath(p))

    present_norm = {_norm(p) for p in present}
    entries = [e for e in os.environ.get("PATH", "").split(os.pathsep) if e]
    rest = [e for e in entries if _norm(e) not in present_norm]
    os.environ["PATH"] = os.pathsep.join(present + rest)
    return True


def forget_detection():
    """Drop the memoised executable and install method. Call after anything
    that changes what is on disk or on PATH, such as an install or update."""
    global _resolved_cli, _resolve_done, _install_method, _install_method_done
    with _resolve_lock:
        _resolved_cli = None
        _resolve_done = False
    _install_method = None
    _install_method_done = False


def ensure_path():
    """Make Claude findable now and on every future launch. Returns True if the
    CLI is resolvable afterwards. Called at startup, before the install check,
    and again after an install."""
    was_visible = shutil.which("claude") is not None
    refresh_path()
    found = shutil.which("claude")
    if not found:
        return False
    # Persist ONLY when the prepend is what rescued the lookup. A CLI already
    # visible sits on a PATH Claudio does not own, possibly the machine-wide
    # one. This also keeps the repair one-shot: the next launch sees Claude at
    # once and writes nothing.
    if not was_visible:
        add_to_user_path(os.path.dirname(found))
    return True


def install():
    """Install Claude Code with Anthropic's native installer. Returns
    (ok, combined_output)."""
    return _run_action(install_command(), INSTALLER_TOOL, "installation",
                       timeout=600)


def _run_action(cmd, tool, action, timeout, via_cmd=False):
    """Run an install or update command. Returns (ok, combined_output), with a
    readable message in place of the output if it could not run at all."""
    try:
        result = _run(cmd, timeout=timeout, via_cmd=via_cmd)
    except FileNotFoundError:
        return False, f"{tool} was not found on this system."
    except subprocess.TimeoutExpired:
        return False, f"The {action} timed out."
    except OSError as exc:
        return False, f"Could not run {tool}: {exc}"
    output = (result.stdout or "") + (result.stderr or "")
    return result.returncode == 0, output.strip()


def installed_version():
    """Return the installed Claude version string, or None if not found."""
    try:
        result = _run(["claude", "--version"], timeout=15, via_cmd=True)
    except (OSError, subprocess.SubprocessError):
        return None
    match = re.search(r"(\d+\.\d+\.\d+)", result.stdout or "")
    return match.group(1) if match else None


def version_of(path, timeout=15):
    """(version, why) for the copy of Claude Code at `path`: its version and
    "", or "" and why it gave none, as a phrase that follows "it"."""
    try:
        result = _run([path, "--version"], timeout=timeout,
                      via_cmd=is_shim_path(path))
    except subprocess.TimeoutExpired:
        return "", f"did not answer within {timeout} seconds"
    except (OSError, subprocess.SubprocessError) as exc:
        return "", f"could not be run ({exc})"
    match = re.search(r"(\d+\.\d+\.\d+)", result.stdout or "")
    if match:
        return match.group(1), ""
    said = ((result.stderr or "").strip() or (result.stdout or "").strip())
    said = said.splitlines()[-1] if said else ""
    return "", (f"answered with an error ({said})" if said
                else "gave no version")


def remove_copy(method, path):
    """Remove the copy of Claude Code at `path`, installed by `method` (as
    `path_install_method` gives it). Returns (ok, output). Only the program
    goes: Claude Code keeps the user's settings, conversations and sign-in in
    its config folder (`paths.claude_config_dir`), which no copy owns."""
    if method == "npm":
        # The folder this copy is in, not the one npm would choose: with two
        # Node.js installs they can differ, and the wrong copy would go.
        ok, output = _run_action(
            ["npm", "uninstall", "-g", "--prefix", npm_prefix_of(path),
             NPM_PKG], "npm", "removal", timeout=300, via_cmd=True)
    elif method == MANAGER:
        command = manager_remove_command()
        ok, output = _run_action(command, command[0], "removal", timeout=300)
    elif method == "native":
        return _remove_native(path)
    else:
        return False, "Claudio does not know how this copy was installed."
    # npm ends with success when the package is not where it looked.
    if ok and os.path.lexists(path):
        return False, (f"{output}\nThe removal ended without an error, but "
                       f"{path} is still there.").strip()
    return ok, output


def _remove_native(path):
    """Anthropic's installer has no uninstall command. Its copy is the
    launcher on PATH and the versions it keeps under ~/.local/share/claude;
    ~/.claude, the config folder, is not part of it.

    The versions are renamed before anything is deleted, which fails whole
    while one of them is running, and are put back if the launcher cannot
    go: a removal that fails leaves the copy as it was."""
    versions = os.path.join(os.path.expanduser("~"), ".local", "share",
                            "claude")
    leaving = versions + ".removing"
    moved = False
    try:
        if os.path.isdir(versions):
            if os.path.isdir(leaving):
                shutil.rmtree(leaving)
            os.rename(versions, leaving)
            moved = True
        os.remove(path)
    except OSError as exc:
        if moved:
            os.rename(leaving, versions)
        return False, f"Could not delete {exc.filename or path}: {exc.strerror}"
    if moved:
        shutil.rmtree(leaving, ignore_errors=True)
        if os.path.isdir(leaving):
            log(f"removal: could not clear {leaving}")
    return True, ""


def version_tuple(version):
    """'2.1.216' -> (2, 1, 216) for comparison. Returns () on anything
    unparseable so a bad string simply sorts lowest."""
    try:
        return tuple(int(p) for p in version.split("."))
    except (AttributeError, ValueError):
        return ()


def _npm_has_claude():
    """True if npm reports @anthropic-ai/claude-code as a global package."""
    try:
        result = _run(
            ["npm", "ls", "-g", NPM_PKG, "--depth=0"], timeout=30, via_cmd=True
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return NPM_PKG in ((result.stdout or "") + (result.stderr or ""))


def detect_install_method(doctor=None):
    """How the on-PATH Claude CLI got there: 'native', `MANAGER`, 'npm',
    'other', or None if Claude Code is not installed at all. `doctor` is
    doctor_summary()'s lines, for a caller that has already read them.

    Claude Code's own answer from `claude doctor` first, since it sees through
    an npm shim, then the path rules. The fallback is not dead weight: doctor's
    text is parsed, and an upstream wording change would quietly stop it
    matching. Costs about a second, cached for the process.
    """
    global _install_method, _install_method_done
    if _install_method_done:
        return _install_method
    if shutil.which("claude"):
        if doctor is None:
            doctor = doctor_summary()
        _install_method = (_doctor_install_method(doctor)
                           or _path_install_method())
    else:
        _install_method = None
    _install_method_done = True
    return _install_method


def _doctor_install_method(doctor):
    """Claude Code's own account of which package manager owns it, or None for
    anything unrecognised, so the caller falls back to the path rules."""
    for line in doctor:
        label, _, value = line.partition(":")
        if label.strip().lower() not in ("package manager", "config install method"):
            continue
        value = value.strip().lower()
        if MANAGER in value:
            return MANAGER
        if "npm" in value:
            return "npm"
        if "native" in value:
            return "native"
    return None


def _path_install_method():
    """Guess the install method from where claude resolves to."""
    path = shutil.which("claude")
    return path_install_method(path) if path else None


def path_install_method(path):
    """Guess how the copy of Claude Code at `path` was installed: 'native',
    `MANAGER`, 'npm' or 'other'. Only an ambiguous path pays for asking
    npm."""
    low = path.lower()
    # Native installer: a standalone executable under ~/.local/bin.
    native = _native_bin_dir()
    if low.startswith(native.lower() + os.sep):
        return "native"
    if f"{os.sep}.local{os.sep}bin{os.sep}" in low:
        return "native"
    if manager_owns(path):
        return MANAGER
    # npm's global launchers sit under the npm prefix (on Windows commonly
    # %APPDATA%\npm, as .cmd and .ps1 shims).
    if is_shim_path(path) or f"{os.sep}npm{os.sep}" in low:
        return "npm"
    if _npm_has_claude():
        return "npm"
    return "other"


# The `subscriptionType` of a claude.ai login on the free plan, which Claude
# Code cannot use. A paid login reports its plan (a Team login reports
# "team"); this one is unconfirmed, taken from `claude_free` among the account
# types in Claude Code's own program, as no free login has been seen yet.
FREE_PLAN = "free"


def on_free_plan(status):
    """Whether `auth_status` data is a login on the free plan."""
    return (isinstance(status, dict) and status.get("loggedIn") is True
            and status.get("subscriptionType") == FREE_PLAN)


def auth_status():
    """The signed-in account from `claude auth status --json`:
        {"loggedIn": bool, "authMethod": str, "apiProvider": str,
         "email": str, "orgId": str, "orgName": str, "subscriptionType": str}
    or {"error": "<human message>"} on any failure.

    via_cmd is required: without it an npm-only Windows machine reports "not
    installed" and misleads the onboarding login step.
    """
    try:
        result = _run(["claude", "auth", "status", "--json"], timeout=15,
                      via_cmd=True)
    except FileNotFoundError:
        return {"error": "Claude Code is not installed on this machine."}
    except subprocess.TimeoutExpired:
        return {"error": "The account probe timed out."}
    except (OSError, subprocess.SubprocessError) as exc:
        return {"error": f"Could not run claude: {exc}"}

    stdout = (result.stdout or "").strip()
    if not stdout:
        stderr = (result.stderr or "").strip()
        return {"error": stderr or "Claude returned no output."}

    # The object alone, not the whole output: Claude Code 2.1.292 ends it with
    # a terminal escape (ESC[2G) even on a pipe, which json.loads rejects.
    try:
        data, _end = json.JSONDecoder().raw_decode(stdout, stdout.find("{"))
    except (json.JSONDecodeError, ValueError):
        return {"error": "Could not parse the account response."}

    if not isinstance(data, dict):
        return {"error": "Unexpected account response format."}
    return data


AVAILABLE = "available"
CURRENT = "current"
UNKNOWN = "unknown"


class UpdateCheck(typing.NamedTuple):
    """The answer to "is there a newer Claude Code?", which has THREE outcomes.

    status is AVAILABLE (version holds the newer one), CURRENT or UNKNOWN.
    Keep UNKNOWN apart from CURRENT: a timed-out or unqueryable check reported
    as "up to date" hides an update that is waiting.
    """

    status: str
    version: str | None = None


def check_for_update(doctor=None, version=None):
    """Ask the tool that would perform the update whether a newer version
    exists.

    `doctor` and `version` are doctor_summary()'s lines and
    installed_version()'s answer when the caller has just read them, so one
    check runs each probe once. None for either means probe it here.
    """
    method = detect_install_method(doctor)
    if method == "npm":
        return _npm_check(version)
    if method == MANAGER:
        newer = manager_check(_run)
        if newer is None:
            return UpdateCheck(UNKNOWN)
        return UpdateCheck(AVAILABLE, newer) if newer else UpdateCheck(CURRENT)
    if method == "native":
        if doctor is None:
            doctor = doctor_summary()
        return _native_check(doctor, version)
    # None (not installed) or 'other' (an install we did not put there and have
    # no way to query). Neither of those is "up to date".
    return UpdateCheck(UNKNOWN)


def _npm_check(current=None):
    """npm has no "is there an update" query, so compare `npm view` (the
    registry's latest) against the installed version ourselves.

    An unreadable installed version is UNKNOWN: treated as older than latest,
    it would announce an update on every check.
    """
    try:
        result = _run(["npm", "view", NPM_PKG, "version"], timeout=60, via_cmd=True)
    except (OSError, subprocess.SubprocessError):
        return UpdateCheck(UNKNOWN)
    match = re.search(r"(\d+\.\d+\.\d+)", result.stdout or "")
    if not match:
        return UpdateCheck(UNKNOWN)
    latest = match.group(1)
    if current is None:
        current = installed_version()
    if not current:
        return UpdateCheck(UNKNOWN)
    if version_tuple(latest) <= version_tuple(current):
        return UpdateCheck(CURRENT)
    return UpdateCheck(AVAILABLE, latest)


# Where Anthropic's installer reads the newest version from: a plain-text
# version number per channel. Not a documented interface, so a failure to read
# it is UNKNOWN, never CURRENT (DevTools/claude_update_probe.py).
NATIVE_RELEASES_URL = "https://downloads.claude.ai/claude-code-releases"


def _native_check(doctor, current=None):
    """A native install has no check-only command: `claude update` installs
    whatever it finds. So the newest version comes from the server the
    installer itself reads, on the channel the install follows.

    Checked even when its own background updater is on: that updater can
    stall for weeks with doctor still reporting it enabled."""
    latest = _native_latest(_update_channel(doctor))
    if current is None:
        current = installed_version()
    if not latest or not current:
        return UpdateCheck(UNKNOWN)
    if version_tuple(latest) <= version_tuple(current):
        return UpdateCheck(CURRENT)
    return UpdateCheck(AVAILABLE, latest)


def _native_latest(channel):
    """The newest version on `channel`, or None if it could not be read."""
    # Imported here: selfupdate.http needs truststore, and the rest of this
    # module runs without the app's virtualenv
    # (DevTools/permission_mode_switch_check.py).
    from selfupdate import http
    try:
        with http.opened(f"{NATIVE_RELEASES_URL}/{channel}", timeout=15) as response:
            text = response.read(64).decode("ascii", "replace")
    except (OSError, ValueError):
        return None
    match = re.fullmatch(r"\s*(\d+\.\d+\.\d+)\s*", text)
    return match.group(1) if match else None


def update():
    """Update Claude Code with whichever tool installed it. Returns
    (ok, combined_output).

    Never falls through to the package manager for an install it did not
    make: it fails on a package it has never heard of, with a message about
    the wrong tool.
    An unrecognised install goes to `claude update`, which at worst declines
    and says why in its own words.
    """
    method = detect_install_method()
    if method == "npm":
        return _npm_update()
    if method == MANAGER:
        return _run_action(manager_update_command(), MANAGER, "update",
                           timeout=300)
    if method is None:
        return False, "Claude Code could not be found on this computer."
    # native, and anything we could not identify.
    return _claude_update()


def _claude_update():
    """Claude Code's own `claude update`, which works whatever the install
    method; on a managed install it defers to the managing tool."""
    return _run_action(
        ["claude", "update"], "Claude Code", "update", timeout=300, via_cmd=True
    )


def _npm_update():
    return _run_action(
        ["npm", "install", "-g", f"{NPM_PKG}@latest"],
        "npm", "update", timeout=300, via_cmd=True,
    )
