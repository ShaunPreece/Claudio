"""The Mac half of `updater`: Claude Code's folder put on the shell's PATH
once, in the login shell's profile, and which installs are Homebrew's and
whether it has a newer one. Plain Python, so it is tested here on any system,
in a home folder of the test's own."""

import os
import subprocess

import pytest

from mac import updater as mac_updater


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(os.path, "expanduser",
                        lambda p: str(tmp_path) + p[1:] if p.startswith("~") else p)
    monkeypatch.setattr(mac_updater, "_login_shell", lambda: "zsh")
    return tmp_path


def _bin(home):
    return os.path.join(str(home), ".local", "bin")


def test_the_folder_is_added_once_in_the_home_form(home):
    assert mac_updater.add_to_user_path(_bin(home)) is True
    assert mac_updater.add_to_user_path(_bin(home)) is False
    text = (home / ".zprofile").read_text(encoding="utf-8")
    assert text.count("export PATH=") == 1
    assert 'export PATH="$HOME' in text and ":$PATH" in text


def test_a_profile_that_already_names_it_is_left_alone(home):
    mine = 'export PATH="$HOME/.local/bin:$PATH"\n'.replace("/", os.sep)
    (home / ".zprofile").write_text(mine, encoding="utf-8")
    assert mac_updater.add_to_user_path(_bin(home)) is False
    assert (home / ".zprofile").read_text(encoding="utf-8") == mine


def test_an_existing_profile_keeps_its_lines(home):
    (home / ".zprofile").write_text("alias ll='ls -l'", encoding="utf-8")
    assert mac_updater.add_to_user_path(_bin(home)) is True
    text = (home / ".zprofile").read_text(encoding="utf-8")
    assert text.startswith("alias ll='ls -l'\n")


def test_a_profile_that_is_not_utf_8_is_added_to_as_it_is(home):
    mine = b"# caf\xe9\n"
    (home / ".zprofile").write_bytes(mine)
    assert mac_updater.add_to_user_path(_bin(home)) is True
    assert (home / ".zprofile").read_bytes().startswith(mine)
    assert mac_updater.add_to_user_path(_bin(home)) is False


@pytest.mark.parametrize("path, owned", [
    ("/opt/homebrew/Caskroom/claude-code/2.1.0/claude", True),
    # npm's, under a Node that Homebrew installed.
    ("/opt/homebrew/lib/node_modules/@anthropic-ai/claude-code/cli.js", False),
])
def test_only_homebrews_cask_is_updated_with_brew(monkeypatch, path, owned):
    monkeypatch.setattr(os.path, "realpath", lambda p: p)
    assert mac_updater.manager_owns(path) is owned


@pytest.mark.parametrize("code, printed, answer", [
    # brew's exit code for a named cask that has an update.
    (1, '{"formulae": [], "casks": [{"name": "claude-code", '
        '"installed_versions": ["2.1.0"], "current_version": "2.1.9"}]}',
     "2.1.9"),
    (0, '{"formulae": [], "casks": []}', ""),
    (1, "", None),
    (1, "Error: no such cask", None),
])
def test_brews_answer_is_what_it_prints_not_its_exit_code(code, printed, answer):
    def run(cmd, timeout):
        return subprocess.CompletedProcess(cmd, code, printed, "")

    assert mac_updater.manager_check(run) == answer


def test_bash_has_its_own_profile_and_another_shell_is_not_guessed_at(
        home, monkeypatch):
    monkeypatch.setattr(mac_updater, "_login_shell", lambda: "bash")
    assert mac_updater.add_to_user_path(_bin(home)) is True
    assert (home / ".bash_profile").exists()
    monkeypatch.setattr(mac_updater, "_login_shell", lambda: "fish")
    assert mac_updater.add_to_user_path(_bin(home) + "2") is False
