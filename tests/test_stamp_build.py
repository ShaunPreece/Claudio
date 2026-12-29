"""The build stamp: the release notes it ships belong to the version being
built, or the build stops, its date is worded as the app words dates, and
Claudio.exe says what it is and who made it."""

import datetime
import os
import re
import shutil
import sys

import pytest


sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "ProjectBuilds"))

import stamp_build

import spoken


@pytest.fixture
def changelog(tmp_path, monkeypatch):
    path = tmp_path / "CHANGELOG.md"
    monkeypatch.setattr(stamp_build, "_CHANGELOG_MD", str(path))
    return path


def test_a_release_does_not_take_its_prerelease_notes(changelog):
    changelog.write_text(
        "## 1.0.0-beta.11 - 15th November 2026\n\n- A beta change.\n",
        encoding="utf-8")
    with pytest.raises(SystemExit):
        stamp_build.changelog_section("1.0.0")


def test_the_version_heading_is_found_with_or_without_a_date(changelog):
    changelog.write_text(
        "## 1.0.0 - 20th November 2026\n\n- Dated.\n\n"
        "## 0.9.0\n\n- Undated.\n",
        encoding="utf-8")
    assert stamp_build.changelog_section("1.0.0") == ["Dated."]
    assert stamp_build.changelog_section("0.9.0") == ["Undated."]


def test_the_build_date_is_worded_as_the_app_words_dates(monkeypatch):
    stamped = {}
    monkeypatch.setattr(stamp_build, "changelog_section", lambda version: [])
    monkeypatch.setattr(stamp_build, "write_build_info",
                        lambda date, git_hash: stamped.update(date=date))
    monkeypatch.setattr(stamp_build, "sync_installer_version", lambda version: None)
    monkeypatch.setattr(stamp_build, "write_release_notes",
                        lambda version, paragraphs: None)
    stamp_build.main()
    assert stamped["date"] == spoken.spoken_date(datetime.date.today())


def test_the_program_and_the_installer_name_the_same_publisher():
    with open(stamp_build._INSTALLER_ISS, encoding="utf-8") as f:
        named = re.search(r'#define AppPublisher "([^"]*)"', f.read())
    assert named.group(1) == stamp_build.PUBLISHER


@pytest.mark.skipif(sys.platform != "win32", reason="a Windows resource")
def test_windows_reads_the_details_put_in_the_program(tmp_path):
    """Written into a copy of the starter program PyInstaller builds
    Claudio.exe from, and read back through Windows."""
    import PyInstaller
    import win32api
    from PyInstaller.utils.win32 import versioninfo

    exe = str(tmp_path / "Claudio.exe")
    shutil.copy(os.path.join(os.path.dirname(PyInstaller.__file__), "bootloader",
                             "Windows-64bit-intel", "runw.exe"), exe)
    versioninfo.write_version_info_to_executable(
        exe, stamp_build.exe_version_resource("1.30.2-beta.1"))

    fixed = win32api.GetFileVersionInfo(exe, "\\")
    assert (fixed["FileVersionMS"], fixed["FileVersionLS"]) == (
        (1 << 16) | 30, 2 << 16)
    language, codepage = win32api.GetFileVersionInfo(
        exe, r"\VarFileInfo\Translation")[0]

    def said(name):
        return win32api.GetFileVersionInfo(
            exe, rf"\StringFileInfo\{language:04x}{codepage:04x}\{name}")

    assert said("CompanyName") == stamp_build.PUBLISHER
    assert said("ProductName") == "Claudio"
    assert said("FileDescription") == "Claudio"
    assert said("FileVersion") == "1.30.2-beta.1"
    assert said("ProductVersion") == "1.30.2-beta.1"
