"""A running app's tray icon is found by the app's own name, never by status
words in another icon's tooltip."""

from selfdrive import names
from selfdrive import run as runs
from win.selfdrive import tray


ICONS = ["Claudio in the background", "DeckAble", "RØDECaster Virtual Device Driver",
         "NVIDIA Settings NVIDIA GeForce Game Ready Driver update is available",
         "Hydra", "Ollama", "Tailscale: Connected. Click for options."]


def test_an_app_is_found_by_its_own_name():
    assert names.icon_for("Hydra", ICONS) == "Hydra"
    assert names.icon_for("DeckAble", ICONS) == "DeckAble"


def test_a_status_after_the_name_still_matches():
    assert names.icon_for("Tailscale", ICONS) == "Tailscale: Connected. Click for options."


def test_a_word_inside_another_tooltip_does_not():
    # Windows Settings is not the NVIDIA icon, whose tooltip contains "Settings".
    assert names.icon_for("Settings", ICONS) is None


def test_a_name_that_only_starts_a_longer_word_does_not():
    assert names.icon_for("Hyd", ICONS) is None


def test_accents_and_case_are_folded():
    assert names.icon_for("rodecaster virtual device driver", ICONS) == \
        "RØDECaster Virtual Device Driver"


def test_an_icon_label_is_its_first_line():
    assert tray._label(" Dropbox 275.4.3565\nUp to date") == "Dropbox 275.4.3565"
    assert tray._label(" OneDrive - Personal\r\nBacked up") == "OneDrive - Personal"
    assert tray._label("") == ""


def test_the_open_item_naming_the_app_is_chosen():
    items = ["Open log folder", "Open AccessCaster", "Announcer", "Quit"]
    assert names.opening_item(items, "AccessCaster") == "Open AccessCaster"


def test_show_and_restore_count_as_opening():
    assert names.opening_item(["Settings", "Show", "Exit"], "DeckAble") == "Show"
    assert names.opening_item(["Restore window", "Exit"], "Hydra") == "Restore window"


def test_a_menu_with_no_opening_item_chooses_nothing():
    assert names.opening_item(["Announcer", "Diagnostic log", "Quit"], "AccessCaster") is None
    assert names.opening_item([], "AccessCaster") is None


def test_open_must_be_the_first_word():
    # "Reopen" and "Can't open" are not the app's Open item.
    assert names.opening_item(["Reopen last file", "Can't open"], "Notes") is None


def test_an_enquiry_during_a_drive_takes_arguments():
    # `open_app` asks for the app by name through `Run.look` during a drive.
    class Stub:
        def _stop_if_aborted(self):
            pass

        def _wait_out_user_pause(self):
            pass
    assert runs.Run.look(Stub(), names.opening_item, ["Open Hydra"], "Hydra") == "Open Hydra"
