"""The Claude Code health check (`claude_health`) and what its window says
(`ui.claude_health`)."""

import os
import sys

import pytest


wx = pytest.importorskip("wx")

import claude_health
import updater
from system_names import COMPUTER
from ui import claude_health as health_ui


# Copies are grouped by folder, and a Mac's os.path cannot split a Windows
# path, so each system needs paths of its own shape.
if sys.platform == "win32":
    NPM = r"C:\Users\x\AppData\Roaming\npm\claude.cmd"
    NATIVE = r"C:\Users\x\.local\bin\claude.exe"
else:
    NPM = "/Users/x/.npm-global/bin/claude"
    NATIVE = "/Users/x/.local/bin/claude"


@pytest.fixture
def machine(monkeypatch, tmp_path):
    """A computer whose copies of Claude Code are `machine.copies`:
    {path: (method, version, why)}, in path order."""
    state = type("Machine", (), {})()
    state.copies = {}
    state.account = {"loggedIn": True, "email": "someone@example.com"}
    state.asked = []
    monkeypatch.setattr(claude_health, "app_data_dir", lambda: str(tmp_path))
    monkeypatch.setattr(updater, "path_matches", lambda: list(state.copies))
    monkeypatch.setattr(updater, "version_of",
                        lambda path: state.copies[path][1:])
    monkeypatch.setattr(updater, "path_install_method",
                        lambda path: state.copies[path][0])

    def auth_status():
        state.asked.append(True)
        return state.account

    monkeypatch.setattr(updater, "auth_status", auth_status)
    monkeypatch.setattr(claude_health, "log", lambda *_a, **_k: None)
    return state


def test_one_working_copy_is_healthy(machine):
    machine.copies = {NATIVE: ("native", "2.1.341", "")}
    report = claude_health.check("test")
    assert report.healthy and report.account == machine.account


def test_a_copy_that_does_not_answer_is_not_asked_for_its_account(machine):
    machine.copies = {NATIVE: ("native", "", "did not answer within 15 seconds")}
    report = claude_health.check("test")
    assert report.problems == (claude_health.NO_ANSWER,)
    assert report.blocking and not machine.asked


def test_a_copy_older_than_the_floor_is_too_old(machine):
    machine.copies = {NPM: ("npm", "1.0.30", "")}
    assert claude_health.check("test").problems == (claude_health.TOO_OLD,)


def test_an_account_check_that_fails_is_a_problem(machine):
    machine.copies = {NATIVE: ("native", "2.1.341", "")}
    machine.account = {"error": "Could not parse the account response."}
    report = claude_health.check("test")
    assert report.problems == (claude_health.NO_ACCOUNT_CHECK,)


def test_no_copy_is_missing(machine):
    assert claude_health.check("test").problems == (claude_health.MISSING,)


def test_two_copies_are_reported_with_the_one_in_use_first(machine):
    machine.copies = {NPM: ("npm", "1.0.30", ""),
                      NATIVE: ("native", "2.1.341", "")}
    report = claude_health.check("test")
    assert report.problems == (claude_health.TOO_OLD,
                               claude_health.SEVERAL_COPIES)
    assert report.in_use.path == NPM


def test_launchers_in_one_folder_are_one_copy(machine, tmp_path):
    folder = tmp_path / "npm"
    folder.mkdir()
    cmd, ps1 = str(folder / "claude.cmd"), str(folder / "claude.ps1")
    machine.copies = {cmd: ("npm", "2.1.341", ""), ps1: ("npm", "2.1.341", "")}
    report = claude_health.check("test")
    assert report.healthy and [c.path for c in report.copies] == [cmd]


def test_a_healthy_result_is_remembered_until_a_file_changes(machine, tmp_path):
    exe = tmp_path / "claude.exe"
    exe.write_bytes(b"x")
    machine.copies = {str(exe): ("native", "2.1.341", "")}
    assert not claude_health.known_settled()
    claude_health.check("test")
    assert claude_health.known_settled()
    exe.write_bytes(b"longer")
    assert not claude_health.known_settled()


def test_a_problem_forgets_the_healthy_result(machine, tmp_path):
    exe = tmp_path / "claude.exe"
    exe.write_bytes(b"x")
    machine.copies = {str(exe): ("native", "2.1.341", "")}
    claude_health.check("test")
    machine.account = {"error": "no"}
    claude_health.check("test")
    assert not claude_health.known_settled()


@pytest.fixture
def two_copies(machine, tmp_path):
    """Two working copies on disk, as their paths."""
    paths = [tmp_path / name / "claude.exe" for name in ("npm", "native")]
    for path in paths:
        path.parent.mkdir()
        path.write_bytes(b"x")
        machine.copies[str(path)] = ("native", "2.1.341", "")
    return paths


def _present(monkeypatch, report, answer):
    """Show the window for `report`, if it is shown, and give `answer`.
    Whether it was."""
    shown = []

    class Dialog:
        def __init__(self, *_args):
            shown.append(True)

        def ShowModal(self):
            return answer

        def Destroy(self):
            pass

    monkeypatch.setattr(health_ui, "HealthDialog", Dialog)
    monkeypatch.setattr(health_ui, "log", lambda *_a, **_k: None)
    health_ui._present(None, report, health_ui.WINDOW_OPENED, None)
    return bool(shown)


def test_copies_kept_are_not_asked_about_again(machine, two_copies, monkeypatch):
    assert _present(monkeypatch, claude_health.check("test"), wx.ID_CANCEL)
    assert claude_health.known_settled()
    # An update to one is checked, and still not asked about.
    two_copies[1].write_bytes(b"longer")
    assert not claude_health.known_settled()
    assert not _present(monkeypatch, claude_health.check("test"), wx.ID_CANCEL)
    assert claude_health.known_settled()


def test_another_copy_is_asked_about_after_two_were_kept(
        machine, two_copies, tmp_path, monkeypatch):
    _present(monkeypatch, claude_health.check("test"), wx.ID_CANCEL)
    machine.copies[str(tmp_path / "third" / "claude.exe")] = (
        "native", "2.1.341", "")
    assert _present(monkeypatch, claude_health.check("test"), wx.ID_CANCEL)


def test_a_fault_is_said_although_the_copies_were_kept(
        machine, two_copies, monkeypatch):
    _present(monkeypatch, claude_health.check("test"), wx.ID_CANCEL)
    machine.copies[str(two_copies[0])] = ("native", "1.0.30", "")
    assert _present(monkeypatch, claude_health.check("test"), wx.ID_CANCEL)
    assert not claude_health.known_settled()


# ---- the words ---------------------------------------------------------------

def _report(*copies, account=None):
    copies = tuple(claude_health.Copy(p, m, v, w) for p, m, v, w in copies)
    problems = []
    if not copies[0].version:
        problems.append(claude_health.NO_ANSWER)
    elif claude_health.too_old(copies[0].version):
        problems.append(claude_health.TOO_OLD)
    if len(copies) > 1:
        problems.append(claude_health.SEVERAL_COPIES)
    return claude_health.Report(tuple(problems), copies, account)


def test_an_old_copy_in_use_is_offered_for_removal_in_the_agreed_words():
    report = _report((NPM, "npm", "1.0.30", ""),
                     (NATIVE, "native", "2.1.341", ""))
    assert health_ui.to_remove(report) is report.copies[0]
    title, text = health_ui.several_copies_text(report, health_ui.SIGN_IN)
    assert title == "Two copies of Claude Code"
    assert text.split("\n\n") == [
        f"Claudio found two copies of Claude Code on this {COMPUTER}: one installed "
        "with npm, version 1.0.30, and one from Anthropic's installer, "
        "version 2.1.341.",
        "Claudio is using the npm copy, which is out of date, and that would "
        "stop signing in from working.",
        "Removing the npm copy is safe to do. It removes only that copy of "
        "the program, and nothing you have done is lost: your projects, "
        "files, conversations, settings and sign-in are kept in your own "
        "Claude folder, which both copies share, and the remaining copy "
        "carries on with all of them."]


def test_with_the_copy_in_use_working_the_other_is_offered():
    report = _report((NATIVE, "native", "2.1.341", ""),
                     (NPM, "npm", "1.0.30", ""))
    assert health_ui.to_remove(report) is report.copies[1]
    _title, text = health_ui.several_copies_text(report, health_ui.WINDOW_OPENED)
    assert ("Claudio is using the copy from Anthropic's installer. The npm "
            "copy is not used") in text


def test_no_removal_leaves_nothing_working():
    report = _report((NPM, "npm", "1.0.30", ""), (NATIVE, "native", "1.0.2", ""))
    assert health_ui.to_remove(report) is None


def test_a_copy_of_unknown_origin_is_never_offered_for_removal():
    report = _report((NATIVE, "native", "2.1.341", ""),
                     (r"D:\tools\claude.exe", "other", "2.1.300", ""))
    assert health_ui.to_remove(report) is None


def test_the_one_copy_windows_give_the_fix():
    silent = _report((NATIVE, "native", "", "did not answer within 15 seconds"))
    title, text = health_ui.one_copy_text(silent, health_ui.SESSION_FAILED)
    assert title == "Claude Code is not answering"
    assert ("did not answer within 15 seconds when Claudio asked for its "
            "version, and that is likely why Claude did not start") in text
    assert updater.MANUAL_INSTALL[1] in text
    old = _report((NPM, "npm", "1.0.30", ""))
    title, text = health_ui.one_copy_text(old, health_ui.WINDOW_OPENED)
    assert title == "Claude Code is out of date"
    assert health_ui.CHECK_ITEM in text


def test_after_a_removal_the_account_is_said():
    assert (health_ui.account_line({"loggedIn": True, "email": "a@b.c"})
            == "You are still signed in as a@b.c.")
    assert "did not change this" in health_ui.account_line({"loggedIn": False})


def test_sign_in_waits_only_for_a_copy_that_cannot_work():
    old = _report((NPM, "npm", "1.0.30", ""))
    assert health_ui.stops_sign_in(old)
    assert not health_ui.stops_sign_in(None)
    missing = claude_health.Report((claude_health.MISSING,), (), None)
    assert not health_ui.stops_sign_in(missing)


# ---- removing a copy -----------------------------------------------------------

def test_removing_the_native_copy_leaves_the_claude_folder(monkeypatch, tmp_path):
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    launcher = tmp_path / ".local" / "bin" / "claude.exe"
    versions = tmp_path / ".local" / "share" / "claude" / "versions"
    config = tmp_path / ".claude" / "settings.json"
    for path in (launcher, versions / "2.1.341", config):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("x")
    assert updater.remove_copy("native", str(launcher)) == (True, "")
    assert not launcher.exists() and not versions.exists()
    assert config.exists()


def test_a_copy_of_unknown_origin_is_not_removed(tmp_path):
    exe = tmp_path / "claude.exe"
    exe.write_text("x")
    ok, _said = updater.remove_copy("other", str(exe))
    assert not ok and os.path.exists(exe)


@pytest.fixture
def native(monkeypatch, tmp_path):
    """A native install, as (launcher, its versions folder)."""
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    launcher = tmp_path / ".local" / "bin" / "claude.exe"
    share = tmp_path / ".local" / "share" / "claude"
    for path in (launcher, share / "versions" / "2.1.341"):
        path.parent.mkdir(parents=True)
        path.write_text("x")
    return launcher, share


@pytest.mark.parametrize("step", ["rename", "remove"])
def test_a_native_removal_that_fails_leaves_the_copy_whole(
        native, monkeypatch, step):
    launcher, share = native
    real = getattr(os, step)

    def refuse(path, *args):
        if str(path) in (str(launcher), str(share)):
            raise PermissionError(13, "Access is denied", str(path))
        return real(path, *args)

    monkeypatch.setattr(updater.os, step, refuse)
    ok, said = updater.remove_copy("native", str(launcher))
    assert not ok and "Access is denied" in said
    assert launcher.exists() and (share / "versions" / "2.1.341").exists()


@pytest.mark.parametrize("goes", [True, False])
def test_npm_removes_from_the_copys_own_folder_and_is_not_taken_at_its_word(
        tmp_path, monkeypatch, goes):
    # npm ends with success when the package is not in the prefix it used.
    launcher = tmp_path / "bin" / "claude"
    launcher.parent.mkdir()
    launcher.write_text("x")
    ran = []

    def run(cmd, **_kwargs):
        ran.append(cmd)
        if goes:
            launcher.unlink()
        return updater.subprocess.CompletedProcess(cmd, 0, "up to date", "")

    monkeypatch.setattr(updater, "_run", run)
    ok, said = updater.remove_copy("npm", str(launcher))
    assert ok is goes
    prefix = ran[0][ran[0].index("--prefix") + 1]
    assert prefix == updater.npm_prefix_of(str(launcher))
    assert ("still there" in said) is not goes


def test_a_result_waits_until_the_window_has_no_dialog_over_it(monkeypatch):
    """The health check that follows a Claude Code update ends while the
    update's own window is still open; its answer waits for that to close."""
    covered = [True, True, False]
    monkeypatch.setattr(health_ui.window_chrome, "behind_a_modal",
                        lambda _window: covered.pop(0))
    waits = []
    monkeypatch.setattr(health_ui.wx, "CallLater",
                        lambda ms, fn, *args: waits.append((ms, fn, args)))
    shown = []
    health_ui._when_free(object(), lambda: shown.append(True))
    while waits:
        ms, fn, args = waits.pop(0)
        assert ms == health_ui._WAIT_MS and not shown
        fn(*args)
    assert shown == [True] and not covered
