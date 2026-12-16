"""The build stamp: the release notes it ships belong to the version being
built, or the build stops, and its date is worded as the app words dates."""

import datetime
import os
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
