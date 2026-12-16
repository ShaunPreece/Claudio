"""Moving the desktop link and the pin with the projects folder. The links
are faked: nothing here touches the real desktop or Quick access."""

import contextlib

import pytest

import folder_links
import settings
from helpers import windows_only


@pytest.fixture
def world(monkeypatch, saved_settings):
    made = {"shortcuts": {}, "pins": set()}

    class Links:
        def make_link(self, folder):
            path = f"desktop/{folder}.lnk"
            made["shortcuts"][path] = folder
            return path

        def remove_link(self, path, folder):
            if made["shortcuts"].get(path) != folder:
                return False
            del made["shortcuts"][path]
            return True

        def pin(self, folder):
            made["pins"].add(folder)

        def unpin(self, folder):
            made["pins"].discard(folder)

    # Windows' words, so the sentences are the same on every system.
    monkeypatch.setattr(folder_links, "session",
                        lambda: contextlib.nullcontext(Links()))
    monkeypatch.setattr(folder_links, "PIN_LABEL", "Pin it")
    monkeypatch.setattr(folder_links, "PIN_NAME", "pinned to Quick access")
    monkeypatch.setattr(folder_links, "SHORTCUT_NAME", "desktop shortcut")
    return saved_settings, made, Links


def test_both_links_follow_the_folder(world):
    saved, made, _links = world
    assert folder_links.add("old", shortcut=True, pin=True) == []
    assert folder_links.follow("old", "new") == []
    assert made["shortcuts"] == {"desktop/new.lnk": "new"}
    assert made["pins"] == {"new"}
    assert saved[settings.PROJECTS_PINNED] == "new"


def test_a_repointed_shortcut_is_left_alone_and_not_remade(world):
    saved, made, _links = world
    folder_links.add("old", shortcut=True, pin=False)
    made["shortcuts"]["desktop/old.lnk"] = "somewhere the user chose"
    folder_links.follow("old", "new")
    assert made["shortcuts"] == {"desktop/old.lnk": "somewhere the user chose"}
    assert saved[settings.PROJECTS_SHORTCUT] is None


def test_a_pin_claudio_did_not_make_is_not_moved(world):
    _saved, made, _links = world
    made["pins"].add("old")
    assert folder_links.follow("old", "new") == []
    assert made["pins"] == {"old"}


def test_a_failure_is_reported_in_words(world, monkeypatch):
    def refuse(_self, _folder):
        raise OSError("no")

    monkeypatch.setattr(world[2], "pin", refuse)
    problems = folder_links.add("new", shortcut=False, pin=True)
    assert problems == ["The folder could not be pinned to Quick access: no"]


def test_a_shortcut_that_cannot_be_removed_is_reported(world, monkeypatch):
    def refuse(_self, _path, _folder):
        raise OSError("in use")

    folder_links.add("old", shortcut=True, pin=False)
    monkeypatch.setattr(world[2], "remove_link", refuse)
    assert folder_links.follow("old", "new") == [
        "The old desktop shortcut could not be moved: in use"]


@windows_only
def test_a_removed_shortcut_is_reported_to_explorer(monkeypatch, tmp_path):
    from win import folder_links as win_links

    # A OneDrive desktop keeps showing a deleted shortcut until told.
    link = tmp_path / "Projects.lnk"
    link.write_text("")

    class Links(win_links.session):
        """A session that reads shortcuts without starting COM."""

        def _wscript(self):
            class Shell:
                def CreateShortcut(self, _path):
                    class Link:
                        TargetPath = r"C:\Projects"
                    return Link()
            return Shell()

    told = []
    monkeypatch.setattr(win_links, "_tell_explorer_deleted", told.append)
    assert Links().remove_link(str(link), r"C:\Projects")
    assert not link.exists()
    assert told == [str(link)]


def test_only_set_root_saves_the_projects_folder():
    """Saved anywhere else, the shortcut and pin stay on the old folder."""
    import ast

    from helpers import project_sources

    writers = []
    for source in project_sources():
        for node in ast.walk(source.tree):
            if isinstance(node, ast.Call):
                written = [node.func.value] if (
                    isinstance(node.func, ast.Attribute)
                    and node.func.attr == "save") else []
            elif isinstance(node, ast.Dict):
                written = [k for k in node.keys if k is not None]
            else:
                continue
            if any(ast.unparse(w).endswith("PROJECTS_ROOT") for w in written):
                writers.append(source.path.name)
    assert writers == ["folder_links.py"]
