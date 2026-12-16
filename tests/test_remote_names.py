"""Every PC on the account lists its windows together on the phone, so each
name ends with the PC's."""

import remote_names
import settings


def test_the_saved_name_wins(saved_settings):
    saved_settings[settings.PC_NAME] = " Shed "
    assert remote_names.launcher_name() == "Claudio: Project Launcher on Shed"
    assert remote_names.project_name("Hydra") == "Claudio: Hydra on Shed"


def test_no_saved_name_is_the_windows_name(monkeypatch, saved_settings):
    saved_settings[settings.PC_NAME] = ""
    monkeypatch.setattr(remote_names.platform, "node", lambda: "LegionLaptop")
    assert remote_names.pc_name() == "LegionLaptop"
