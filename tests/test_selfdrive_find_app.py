"""Finding an app by the name Claude gives: the exact name, a name run
together, names differing by a symbol, and never a user guide."""

from win.selfdrive import apps


def start_menu(monkeypatch, labels):
    monkeypatch.setattr(apps, "_roots", lambda: [])
    monkeypatch.setattr(apps, "_store_apps",
                        lambda: [(label, label) for label in labels])


def test_the_exact_name_is_no_question(monkeypatch):
    # Every word of the app's name is in its user guide's, so they tie.
    start_menu(monkeypatch, ["QUILL for All", "QUILL for All Guide"])
    assert [label for label, _p, _s in apps.find("QUILL for All")] == [
        "QUILL for All"]


def test_a_name_run_together_is_found_by_its_spelling(monkeypatch):
    start_menu(monkeypatch, ["QUILL for All", "Notepad", "Paint"])
    assert [label for label, _p, _s in apps.find("Quill4all")] == [
        "QUILL for All"]


def test_names_that_differ_by_a_symbol_are_two_apps(monkeypatch):
    start_menu(monkeypatch, ["Notepad++", "Notepad"])
    assert [label for label, _p, _s in apps.find("Notepad")] == ["Notepad"]
    assert [label for label, _p, _s in apps.find("Notepad++")] == ["Notepad++"]


def test_an_unreadable_apps_folder_leaves_the_start_menu(monkeypatch, tmp_path):
    import win32com.client

    def refuse(_name):
        raise OSError("no shell")

    (tmp_path / "Notepad.lnk").write_bytes(b"")
    logged = []
    monkeypatch.setattr(apps, "_roots", lambda: [str(tmp_path)])
    monkeypatch.setattr(win32com.client, "Dispatch", refuse)
    monkeypatch.setattr(apps, "_log", logged.append)
    assert [label for label, _p, _s in apps.find("Notepad")] == ["Notepad"]
    assert any("Apps folder" in line for line in logged)


def test_a_user_guide_is_never_what_was_meant(monkeypatch):
    start_menu(monkeypatch, ["QUILL for All User Guide"])
    assert apps.find("QUILL for All") == []
