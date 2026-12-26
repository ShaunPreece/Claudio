"""Opening a project from the phone: matching a spoken name to a folder, and
what the open_project tool tells Claude."""

import asyncio
import contextlib
import os
from types import SimpleNamespace

import pytest

import autostart
import launcher
import project_tools as pt
import settings


NAMES = ["Access Caster", "Claudio", "Dial", "Hydra", "KeyAble", "DeckAble"]


@pytest.mark.parametrize("asked, found", [
    ("hydra", "Hydra"),
    ("  Claudio ", "Claudio"),
    ("caster", "Access Caster"),
    ("Key", "KeyAble"),
    ("di", "Dial"),            # a unique prefix wins over the "di" in Claudio
])
def test_a_close_name_finds_the_one_project(asked, found):
    assert pt.find_project(asked, NAMES) == (found, [])


def test_an_ambiguous_name_offers_the_candidates():
    assert pt.find_project("able", NAMES) == (None, ["KeyAble", "DeckAble"])


def test_an_unknown_or_empty_name_finds_nothing():
    assert pt.find_project("Slack", NAMES) == (None, [])
    assert pt.find_project("", NAMES) == (None, [])


def test_hidden_folders_and_files_are_not_projects(tmp_path):
    (tmp_path / "Hydra").mkdir()
    (tmp_path / ".git").mkdir()
    (tmp_path / "notes.txt").write_text("")
    assert pt.project_names(str(tmp_path)) == ["Hydra"]


@pytest.fixture
def root(tmp_path, monkeypatch, saved_settings):
    for name in ("Hydra", "Dial"):
        (tmp_path / name).mkdir()
    saved_settings[settings.PROJECTS_ROOT] = str(tmp_path)
    launched = []
    monkeypatch.setattr(pt, "launch_new_instance",
                        lambda path, remote: launched.append((path, remote)))
    return tmp_path, launched


def _open(name, remote=True):
    tools = {t.name: t for t in pt.build_tools(lambda: remote)}
    return asyncio.run(tools["open_project"].handler({"name": name}))


def test_open_project_launches_with_the_callers_remote_control(root):
    tmp_path, launched = root
    result = _open("hydra", remote=True)
    assert launched == [(str(tmp_path / "Hydra"), True)]
    assert "Claudio: Hydra" in result["content"][0]["text"]
    assert not result.get("is_error")


def test_open_project_without_remote_control_opens_a_plain_window(root):
    _tmp, launched = root
    _open("Dial", remote=False)
    assert launched[0][1] is False


class Held:
    """A folder another window holds."""

    def __init__(self, _path):
        pass

    def acquire(self):
        return False

    def holder_pid(self):
        return "4321"


def test_a_project_already_open_is_refused_in_words(root, monkeypatch):
    _tmp, launched = root
    monkeypatch.setattr(pt, "FolderLock", Held)
    result = _open("Hydra", remote=False)
    assert launched == []
    assert result["is_error"]
    assert "already open" in result["content"][0]["text"]


def test_from_the_phone_an_open_project_switches_remote_control_on(
        root, monkeypatch):
    tmp_path, launched = root
    asked = []

    def turn_on(pid, folder):
        asked.append((pid, folder))
        return {"on": True, "name": "Claudio: Hydra"}

    monkeypatch.setattr(pt, "FolderLock", Held)
    monkeypatch.setattr(pt.peers, "turn_on_remote", turn_on)
    result = _open("Hydra")
    assert launched == []
    assert asked == [(4321, str(tmp_path / "Hydra"))]
    assert not result.get("is_error")
    assert "now on in that window" in result["content"][0]["text"]


def test_an_open_project_that_cannot_switch_on_says_why(root, monkeypatch):
    monkeypatch.setattr(pt, "FolderLock", Held)
    monkeypatch.setattr(pt.peers, "turn_on_remote", lambda _pid, _folder: {
        "on": False, "reason": "Claude is not running there."})
    result = _open("Hydra")
    assert result["is_error"]
    assert "Claude is not running there." in result["content"][0]["text"]


def test_projects_are_listed_one_per_line(root):
    tools = {t.name: t for t in pt.build_tools(lambda: True)}
    result = asyncio.run(tools["list_projects"].handler({}))
    assert result["content"][0]["text"] == "Projects:\n- Dial\n- Hydra"


def test_an_unknown_project_lists_what_there_is(root):
    _tmp, launched = root
    result = _open("Slack")
    assert launched == []
    assert "Dial, Hydra" in result["content"][0]["text"]


def test_a_window_opened_normally_drops_the_remote_control_request(monkeypatch):
    """Otherwise every window opened from a phone-opened window would register
    with the phone as well."""
    seen = {}

    class Proc:
        pid = 0

    def fake_popen(cmd, env, **_kw):
        seen.update(env)
        return Proc()

    monkeypatch.setenv(launcher.REMOTE_CONTROL_ENV, "1")
    monkeypatch.setattr(launcher.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(launcher, "open",
                        lambda *a, **k: contextlib.nullcontext(), raising=False)
    launcher.launch_new_instance("C:\\x")
    assert launcher.REMOTE_CONTROL_ENV not in seen
    launcher.launch_new_instance("C:\\x", remote_control=True)
    assert seen[launcher.REMOTE_CONTROL_ENV] == "1"


def test_the_sign_in_command_starts_the_launcher():
    assert autostart.launch_command()[-1] == autostart.TRAY_ARG


def test_a_window_is_told_what_opened_it_once(monkeypatch):
    """Claude's commands, and a window opened from the new one, must not
    inherit the window it came from."""
    seen = []
    monkeypatch.setattr(
        launcher.subprocess, "Popen",
        lambda _cmd, env, **_kw: seen.append(env) or SimpleNamespace(pid=0))
    launcher.launch_new_instance("C:\\x", opener=42)
    monkeypatch.setenv(launcher.OPENER_ENV, seen[0][launcher.OPENER_ENV])
    launcher.launch_new_instance("C:\\x")
    assert launcher.OPENER_ENV not in seen[1]
    assert launcher.take_opener() == (os.getpid(), 42)
    assert launcher.take_opener() is None
