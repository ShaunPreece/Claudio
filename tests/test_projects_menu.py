"""The Projects menu puts the user's projects first and claims no letters.

First letter navigation is how a project is reached from the keyboard. A menu
mnemonic beats it, and a unique mnemonic ACTIVATES its item instead of moving
to it, so a housekeeping item holding "&f" swallows the F meant for a project
called FireStick and opens a folder picker. Project names are the user's, so
no letter can be reserved in advance.
"""

import pytest


wx = pytest.importorskip("wx")

pytestmark = pytest.mark.usefixtures("no_focus")

import folder_links  # noqa: E402
import project_tools  # noqa: E402
import settings  # noqa: E402
from ui import projects_menu as menus  # noqa: E402


@pytest.fixture
def projects_menu(app):
    """Builds the Projects menu of a hidden frame, destroyed after the test so
    no frame outlives it among the top-level windows."""
    frames = []

    def build():
        frame = wx.Frame(None)
        frames.append(frame)
        bar = wx.MenuBar()
        built = menus.ProjectsMenu(frame)
        built.build(bar)
        frame.SetMenuBar(bar)
        built.repopulate()
        return built.menu

    yield build
    for frame in frames:
        frame.Destroy()
    app.Yield(True)


@pytest.fixture
def projects(projects_menu, tmp_path):
    """The Projects menu over the folders given to it."""
    def build(names):
        for name in names:
            (tmp_path / name).mkdir()
        settings.PROJECTS_ROOT.save(str(tmp_path))
        return projects_menu()
    return build


def labels(menu):
    """Every item in order, separators as None and the submenu marked."""
    out = []
    for item in menu.GetMenuItems():
        if item.IsSeparator():
            out.append(None)
        elif item.GetSubMenu() is not None:
            out.append(item.GetItemLabelText() + " >")
        else:
            out.append(item.GetItemLabelText())
    return out


def test_the_projects_come_first_and_the_rest_below_a_separator(projects):
    menu = projects(["Hydra", "Claudio", "FireStick"])
    assert labels(menu) == [
        "Claudio", "FireStick", "Hydra", None,
        "Assistant", "Project folder actions >",
    ]


def test_the_projects_are_listed_as_the_phone_lists_them(projects, tmp_path):
    # Sorted ignoring case, as `project_tools.project_names` does.
    menu = projects(["app", "Hydra", ".git"])
    assert labels(menu)[:2] == ["app", "Hydra"]
    assert labels(menu)[:2] == project_tools.project_names(str(tmp_path))


def test_nothing_at_the_top_level_claims_a_letter(projects):
    # A mnemonic here would fire its own item instead of reaching a project.
    menu = projects(["FireStick"])
    for item in menu.GetMenuItems():
        if not item.IsSeparator():
            assert "&" not in item.GetItemLabel()


def test_an_ampersand_in_a_folder_name_is_not_a_mnemonic(projects):
    # Raw, "R&D" draws as "RD" and claims D.
    menu = projects(["R&D"])
    first = menu.GetMenuItems()[0]
    assert first.GetItemLabel() == "R&&D"
    assert first.GetItemLabelText() == "R&D"


def test_the_housekeeping_keeps_its_own_mnemonics(projects):
    menu = projects([])
    actions = menu.GetMenuItems()[-1].GetSubMenu()
    assert labels(actions) == [
        "Create new project...", "Open folder as project...",
        "Set projects folder...",
        "Open projects folder in "
        + folder_links.FILE_MANAGER.replace("&", ""),
    ]
    # Unique down here, where the only competition is each other.
    keys = [item.GetItemLabel().split("&")[1][0].lower()
            for item in actions.GetMenuItems()]
    assert keys[:3] == ["c", "o", "f"] and len(set(keys)) == 4


def test_no_projects_folder_leaves_the_fixed_items(projects_menu):
    assert labels(projects_menu()) == [
        None, "Assistant", "Project folder actions >"]


def test_a_window_that_cannot_be_started_says_why(app, monkeypatch):
    from types import SimpleNamespace

    def refused(_folder, opener):
        raise OSError("access is denied")

    said = []
    monkeypatch.setattr(menus, "launch_new_instance", refused)
    built = menus.ProjectsMenu.__new__(menus.ProjectsMenu)
    built.frame = SimpleNamespace(
        GetHandle=lambda: 7,
        notify=lambda text, _title: said.append(text))
    built._launch(r"C:\projects\example", "Opening example.")
    assert said == [r"Could not open C:\projects\example in a new window: "
                    "access is denied"]


@pytest.fixture
def hub(monkeypatch, tmp_path):
    """A window on the projects folder, or on `cwd`, opening a project from
    its menu. Returns the menu, what was launched, where the window moved
    and what was said."""
    from types import SimpleNamespace

    def build(in_use=False, remote=False, cwd=tmp_path):
        record = SimpleNamespace(launched=[], moved=[], said=[])
        settings.PROJECTS_ROOT.save(str(tmp_path))
        monkeypatch.setattr(menus.foreground, "own_handle", lambda _frame: 7)
        monkeypatch.setattr(
            menus, "launch_new_instance",
            lambda folder, opener: record.launched.append((folder, opener)))
        built = menus.ProjectsMenu.__new__(menus.ProjectsMenu)
        built.frame = SimpleNamespace(
            cwd=str(cwd), launcher=False,
            conversation_in_progress=lambda: in_use,
            remote=SimpleNamespace(active=remote),
            restart_engine=lambda cwd: record.moved.append(cwd),
            transcript=SimpleNamespace(announce=record.said.append))
        return built, record
    return build


def test_an_unused_hub_window_becomes_the_project(hub, tmp_path):
    built, record = hub()
    built.open(str(tmp_path / "Hydra"))
    assert record.moved == [str(tmp_path / "Hydra")]
    assert record.launched == [] and record.said == []


@pytest.mark.parametrize("in_use, remote", [(True, False), (False, True)])
def test_a_hub_window_in_use_keeps_its_session(hub, tmp_path, in_use, remote):
    # Moving it would stop a running turn or cut the phone off.
    built, record = hub(in_use=in_use, remote=remote)
    built.open(str(tmp_path / "Hydra"))
    assert record.moved == []
    assert record.launched == [(str(tmp_path / "Hydra"), 7)]
    assert record.said == ["Opening Hydra in a new window, so this "
                           "conversation carries on."]


def test_opening_a_project_says_so_and_names_the_window_to_tell(hub, tmp_path):
    # Its own window takes a second or more to appear.
    built, record = hub(cwd=tmp_path / "Claudio")
    built.open(str(tmp_path / "Hydra"))
    assert record.launched == [(str(tmp_path / "Hydra"), 7)]
    assert record.said == ["Opening Hydra."]
