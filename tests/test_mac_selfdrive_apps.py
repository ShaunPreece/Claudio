"""Finding an installed Mac app by the name the user said
(`mac/selfdrive/apps`), over a made-up Applications folder."""

import pytest


pytest.importorskip("AppKit")

from mac.selfdrive import apps


@pytest.fixture
def applications(tmp_path, monkeypatch):
    for bundle in ("Safari.app", "TextEdit.app", "Utilities/Terminal.app",
                   "Setapp/CleanShot X.app", "Foo Uninstaller.app"):
        (tmp_path / bundle).mkdir(parents=True)
    # A bundle's own contents are never searched.
    (tmp_path / "Safari.app" / "Contents" / "Helper.app").mkdir(parents=True)
    monkeypatch.setattr(apps, "_ROOTS", (str(tmp_path),))


@pytest.mark.usefixtures("applications")
def test_apps_in_folders_are_found_but_not_inside_bundles():
    labels = sorted(label for label, _path in apps.installed())
    assert labels == ["CleanShot X", "Safari", "Terminal", "TextEdit"]


@pytest.mark.usefixtures("applications")
def test_the_name_itself_is_the_only_answer():
    found = apps.find("textedit")
    assert [(label, score) for label, _path, score in found] == [("TextEdit", 1.0)]
    assert found[0][1].endswith("TextEdit.app")
