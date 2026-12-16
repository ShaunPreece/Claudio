"""Each window in a list of targets names the app it belongs to.

A title alone is ambiguous: "Settings" is Windows Settings or any app's own
settings window.
"""

from selfdrive.channel import Target
from win.selfdrive import desktop


FRAME = 100
CORE = 200


def test_the_app_is_named_beside_the_title():
    assert Target(1, "Settings", "Hydra").listing() == "1: Settings (app: Hydra)"


def test_an_app_is_named_even_when_it_repeats_the_title():
    # Windows Settings: title "Settings", app "Settings". Leaving the app out
    # makes it indistinguishable from an app's own window titled "Settings".
    assert Target(1, "Settings", "Settings").listing() == "1: Settings (app: Settings)"


def test_an_unknown_app_leaves_the_title_alone():
    assert Target(1, "Settings").listing() == "1: Settings"


def _store_frame(monkeypatch, core):
    monkeypatch.setattr(desktop.win32gui, "GetClassName",
                        lambda hwnd: desktop._STORE_FRAME)
    monkeypatch.setattr(desktop.win32gui, "FindWindowEx",
                        lambda parent, after, cls, title: core)
    monkeypatch.setattr(desktop.win32process, "GetWindowThreadProcessId",
                        lambda hwnd: (1, 4242))
    monkeypatch.setattr(desktop.apps, "image_path",
                        lambda pid: r"c:\windows\systemsettings.exe"
                        if pid == 4242 else "")
    monkeypatch.setattr(desktop.apps, "app_name",
                        lambda path: {r"c:\windows\systemsettings.exe": "Settings",
                                      r"c:\windows\applicationframehost.exe":
                                          "Application Frame Host"}[path])


def test_a_store_app_is_named_by_the_app_not_its_frame_host(monkeypatch):
    _store_frame(monkeypatch, CORE)
    assert desktop._owning_app(
        FRAME, r"c:\windows\applicationframehost.exe") == "Settings"


def test_a_store_frame_with_no_app_inside_names_nothing(monkeypatch):
    _store_frame(monkeypatch, 0)
    assert desktop._owning_app(
        FRAME, r"c:\windows\applicationframehost.exe") == ""
