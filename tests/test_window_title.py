"""The main window's title leads with what tells one Claudio window from
another, since Alt+Tab reads it from the start, and ends with the app's name."""

import pytest

from helpers import windows_only


pytest.importorskip("wx")

from ui.window_chrome import ordinal, parent_name, window_title


@pytest.fixture(autouse=True)
def _installed(monkeypatch):
    monkeypatch.delenv("CLAUDE_TERM_LABEL", raising=False)


def test_a_project_window_leads_with_its_folder():
    assert window_title("Hydra") == "Hydra. Claudio Project"


def test_a_further_window_on_the_same_folder_says_which_window():
    assert window_title("Hydra", number=2) == "Hydra, second window. Claudio Project"
    assert window_title("Hydra", number=3) == "Hydra, third window. Claudio Project"


def test_a_different_folder_of_the_same_name_says_where_it_is():
    assert window_title("App", parent="Old") == "App, in Old. Claudio Project"
    assert (window_title("App", number=2, parent="Old")
            == "App, in Old, second window. Claudio Project")


def test_remote_control_follows_the_folder():
    assert (window_title("Hydra", number=2, remote=True)
            == "Hydra, second window. Remote Control on. Claudio Project")


def test_the_path_comes_last():
    assert (window_title("Hydra", path=r"C:\Projects\Hydra")
            == r"Hydra. Claudio Project. C:\Projects\Hydra")


def test_the_launcher_and_the_assistant_lead_with_their_role():
    assert (window_title("Projects", launcher=True)
            == "Project Launcher. Projects. Claudio")
    assert window_title("Claudio Assistant", assistant=True) == "Assistant. Claudio"


def test_a_dev_window_says_so_after_the_folder(monkeypatch):
    monkeypatch.setenv("CLAUDE_TERM_LABEL", "DEV")
    assert window_title("ClaudeSandbox") == "ClaudeSandbox. Claudio (DEV) Project"


@pytest.mark.parametrize("number, word", [
    (2, "second"), (10, "tenth"), (11, "11th"), (13, "13th"), (21, "21st"),
    (22, "22nd"), (103, "103rd"), (112, "112th")])
def test_ordinals(number, word):
    assert ordinal(number) == word


@windows_only
def test_the_parent_of_a_folder_at_a_drive_root_is_the_drive():
    assert parent_name(r"D:\Old\App") == "Old"
    assert parent_name("D:\\App") == "D:"
