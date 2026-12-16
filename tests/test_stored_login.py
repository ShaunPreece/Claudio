"""The saved login's signature, which a sign-in watches for the change that
means it worked: a credentials file on Windows, a keychain item on a Mac."""

import subprocess

from helpers import windows_only


# `security find-generic-password -s` as it lists an item's attributes.
_LISTING = """keychain: "/Users/someone/Library/Keychains/login.keychain-db"
class: "genp"
attributes:
    "cdat"<timedate>=0x32303236313132363130323833335A00  "20261126102833Z\\000"
    "mdat"<timedate>=0x32303236313231343030313630335A00  "20261214001603Z\\000"
    "svce"<blob>="Claude Code-credentials"
"""


def _security(monkeypatch, returncode, stdout):
    from mac import updater

    asked = []

    def run(command, **_kwargs):
        asked.append(command)
        return subprocess.CompletedProcess(command, returncode, stdout, "")

    monkeypatch.setattr(updater.subprocess, "run", run)
    return updater, asked


def test_the_mac_signature_is_the_keychain_items_modification_time(
        monkeypatch):
    updater, asked = _security(monkeypatch, 0, _LISTING)
    assert updater.stored_login_signature() == "20261214001603Z"
    # Attributes only: -g or -w would print the secret.
    assert not {"-g", "-w"} & set(asked[0])


def test_no_keychain_item_is_no_mac_login(monkeypatch):
    updater, _asked = _security(monkeypatch, 44, "")
    assert updater.stored_login_signature() is None


@windows_only
def test_the_windows_signature_follows_the_credentials_file(tmp_path,
                                                           monkeypatch):
    from win import updater

    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    assert updater.stored_login_signature() is None
    (tmp_path / ".credentials.json").write_text("old login")
    before = updater.stored_login_signature()
    (tmp_path / ".credentials.json").write_text("new login")
    assert updater.stored_login_signature() not in (None, before)
