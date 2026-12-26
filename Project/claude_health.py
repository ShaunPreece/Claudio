"""Whether the Claude Code on this computer is one Claudio can drive.

Claudio ships no Claude Code of its own and uses whatever copy the computer
already has, so a copy that is broken, too old, or shadowed by a second copy
breaks it with nothing to say why. `check` answers four questions: does the
copy in use answer `--version` in time, is it at least `MIN_VERSION`, does
`auth status --json` parse, and is it the only copy on the path. Each copy
is a folder on the path holding a `claude`, after following links, so npm's
claude.cmd and claude.ps1 count once, as do winget's link and its target.

Every result goes to claude-code.log. One with nothing to say is remembered
by the files' dates and sizes (`stamp`), so a window opening after it costs a
stat of each `claude` on the path rather than running any of them. Copies the
user has chosen to keep (`keep_copies`) are nothing to say, whatever version
each updates to.

No wx: the window that says so is `ui.claude_health`.
"""

import json
import os
from typing import NamedTuple

import updater
from applog import log
from paths import app_data_dir


# The Agent SDK's own floor (MINIMUM_CLAUDE_CODE_VERSION in its subprocess
# transport). What Claudio itself needs from the CLI, `auth status --json`
# among it, is checked by running it rather than by a version.
MIN_VERSION = "2.0.0"

# The problems, most fundamental first. Only the first that applies to the
# copy in use is reported for it: a copy that does not answer cannot be
# asked for its account.
MISSING = "missing"
NO_ANSWER = "no answer"
TOO_OLD = "too old"
NO_ACCOUNT_CHECK = "no account check"
SEVERAL_COPIES = "several copies"

# The problems that stop Claude Code working, rather than only being worth
# knowing about.
BLOCKING = (MISSING, NO_ANSWER, TOO_OLD, NO_ACCOUNT_CHECK)

_CACHE_FILE = "claude-health.json"


class Copy(NamedTuple):
    """`path` as found on the path; `method` as `updater.path_install_method`
    gives it; `version` "" when it gave none, and `why` then says why, as a
    phrase that follows "it"."""
    path: str
    method: str
    version: str
    why: str

    @property
    def works(self):
        return bool(self.version) and not too_old(self.version)


class Report(NamedTuple):
    """`copies`: every copy on the path, the one in use first. `account`:
    `updater.auth_status`'s answer, or None when the copy in use was not
    asked."""
    problems: tuple
    copies: tuple
    account: dict | None

    @property
    def healthy(self):
        return not self.problems

    @property
    def blocking(self):
        return any(problem in BLOCKING for problem in self.problems)

    @property
    def in_use(self):
        return self.copies[0] if self.copies else None


def too_old(version):
    return updater.version_tuple(version) < updater.version_tuple(MIN_VERSION)


def _copy_paths():
    """The first `claude` in each distinct folder on the path, in path
    order."""
    seen = set()
    out = []
    for path in updater.path_matches():
        folder = os.path.normcase(os.path.dirname(os.path.realpath(path)))
        if folder not in seen:
            seen.add(folder)
            out.append(path)
    return out


def check(when):
    """The report, after logging it. `when` names the moment, for the log.
    Runs every copy, so never on the UI thread."""
    copies = []
    for path in _copy_paths():
        version, why = updater.version_of(path)
        copies.append(Copy(path, updater.path_install_method(path), version,
                           why))
    problems = []
    account = None
    if not copies:
        problems.append(MISSING)
    elif not copies[0].version:
        problems.append(NO_ANSWER)
    elif too_old(copies[0].version):
        problems.append(TOO_OLD)
    else:
        account = updater.auth_status()
        if "error" in account:
            problems.append(NO_ACCOUNT_CHECK)
    if len(copies) > 1:
        problems.append(SEVERAL_COPIES)
    report = Report(tuple(problems), tuple(copies), account)
    _log(when, report)
    _remember(stamp=stamp() if settled(report) else None)
    return report


def settled(report):
    """Whether there is nothing to tell the user: healthy, or only several
    copies they have chosen to keep."""
    return report.healthy or (
        report.problems == (SEVERAL_COPIES,)
        and _remembered().get("kept") == _folders(report))


def keep_copies(report):
    """The user has seen that there are these several copies and keeps them."""
    _remember(kept=_folders(report), stamp=stamp())


def _folders(report):
    """Which copies these are. By where each is found: an update changes a
    copy's files and version, and not what the user decided about it."""
    return sorted(os.path.normcase(copy.path) for copy in report.copies)


def known_settled():
    """Whether the copies on the path are the ones the last check with
    nothing to say saw, unchanged. Cheap enough for the UI thread: a stat of
    each."""
    saved = _remembered().get("stamp")
    return saved is not None and saved == stamp()


def stamp():
    """Each `claude` on the path and what it links to, with its date and
    size, as a list a JSON file can hold."""
    out = []
    for path in updater.path_matches():
        for each in dict.fromkeys((path, os.path.realpath(path))):
            try:
                info = os.stat(each)
            except OSError:
                continue
            out.append([each, info.st_mtime_ns, info.st_size])
    return out


def _cache_path():
    return os.path.join(app_data_dir(), _CACHE_FILE)


def _remembered():
    """{"stamp": the last settled stamp, "kept": the copies kept}, either
    missing or None when there is none."""
    try:
        with open(_cache_path(), encoding="utf-8") as handle:
            saved = json.load(handle)
    except (OSError, ValueError):
        return {}
    return saved if isinstance(saved, dict) else {}


def _remember(**changes):
    """Save `changes` over what is remembered. Every window is its own
    process, so the file is replaced whole."""
    path = _cache_path()
    try:
        temp = f"{path}.{os.getpid()}.tmp"
        with open(temp, "w", encoding="utf-8") as handle:
            json.dump({**_remembered(), **changes}, handle)
        os.replace(temp, path)
    except OSError as exc:
        log(f"health: could not save the result: {exc}", name="claude-code")


def _log(when, report):
    copies = "; ".join(
        f"{c.path} ({c.method}, {c.version or 'no version: ' + c.why})"
        for c in report.copies) or "none on the path"
    if report.healthy:
        verdict = "healthy"
    else:
        verdict = "problems: " + ", ".join(report.problems)
        if NO_ACCOUNT_CHECK in report.problems:
            verdict += f" ({report.account.get('error')})"
    log(f"health check ({when}): {verdict}. Copies: {copies}",
        name="claude-code")
