"""The pure rules behind Claudio's own update check: version ordering, the
index document, the verdict, how often to look, and every sentence.

Nearly all of these pin a failure that is SILENT in the field. An off-by-one
in the comparison shows up as a user never being offered anything, which looks
exactly like no release having happened; a sentence that merges two outcomes
hides the one the signing scheme exists to catch.
"""

import datetime

import pytest

from helpers import index_json
from selfupdate import check as checks
from selfupdate import downloader, indexfile, phrases
from selfupdate.versions import UpdateVersion


def version(text):
    return UpdateVersion.parse(text)


# ---- versions -------------------------------------------------------------

@pytest.mark.parametrize("text,parts", [
    ("1.0.0", (1, 0, 0)),
    ("1.28.0", (1, 28, 0)),
    ("10.2.33", (10, 2, 33)),
])
def test_the_numbers_are_read(text, parts):
    v = version(text)
    assert (v.major, v.minor, v.patch) == parts


def test_build_metadata_is_ignored():
    assert version("1.29.0+abc123") == version("1.29.0")


def test_numeric_prerelease_identifiers_compare_as_numbers():
    # The trap this type exists to close: textually, "beta.9" sorts after
    # "beta.10", so a string compare offers a downgrade.
    assert version("1.0.0-beta.10") > version("1.0.0-beta.9")


def test_a_release_is_newer_than_any_prerelease_of_the_same_number():
    assert version("1.0.0") > version("1.0.0-beta.24")


@pytest.mark.parametrize("later,earlier", [
    ("2.0.0", "1.99.99"),
    ("1.29.0", "1.28.9"),
    ("1.28.1", "1.28.0"),
    ("1.0.0-beta.2", "1.0.0-beta.1"),
    ("1.0.0-beta.1.2", "1.0.0-beta.1"),
])
def test_the_later_version_wins(later, earlier):
    assert version(later) > version(earlier)


def test_a_version_is_not_newer_than_itself():
    assert not version("1.28.0") > version("1.28.0")


def test_a_numeric_identifier_sorts_before_a_word():
    assert version("1.0.0-beta.2") < version("1.0.0-beta.rc")


@pytest.mark.parametrize("text", [
    None, "", "   ", "v1", "1.0", "1.0.0.0", "1.0.x", "1.0.0-", "1.0.0-a..b",
    "-1.0.0", "1. 0.0",
])
def test_what_is_not_a_version_is_refused(text):
    assert version(text) is None


def test_the_track_is_read_off_the_version():
    assert checks.track_for(version("1.28.0")) == "stable"
    assert checks.track_for(version("1.29.0-beta.1")) == "beta"
    # A build whose version cannot be read still has to name a folder.
    assert checks.track_for(None) == "stable"


def test_the_index_url_follows_the_platform_and_track():
    assert checks.index_url(version("1.28.0"), "windows-x64").endswith(
        "/claudio/windows-x64/stable/index.json")
    assert checks.signature_url(version("1.29.0-beta.1"), "windows-arm64").endswith(
        "/claudio/windows-arm64/beta/index.json.sig")


def test_the_platform_is_the_buckets_folder_name():
    # These strings are the bucket's folder names, which UpdateKit's publisher
    # writes.
    assert checks.platform_for("win-amd64") == "windows-x64"
    assert checks.platform_for("win-arm64") == "windows-arm64"
    assert checks.platform_for("win32") is None
    # A Mac's name carries the oldest macOS it runs on, which varies.
    assert checks.platform_for("macosx-26.0-arm64") == "macos-arm64"
    assert checks.platform_for("macosx-11.0-x86_64") == "macos-x64"
    assert checks.platform_for("macosx-10.9-universal2") == "macos-arm64"
    assert checks.platform_for("macosx-11.0-ppc") is None


# ---- the index document ---------------------------------------------------

def test_a_good_index_is_read():
    read = indexfile.parse(index_json())
    assert str(read.version) == "1.29.0"
    assert read.url == "https://updates.example.com/ClaudioSetup.exe"
    assert read.notes == "Fixed a thing."
    assert read.released == datetime.date(2026, 10, 24)


def test_the_hash_is_lower_cased_so_a_comparison_cannot_miss_on_case_alone():
    assert indexfile.parse(index_json(sha256="A" * 64)).sha256 == "a" * 64


@pytest.mark.parametrize("url", [
    "http://updates.example.com/x.exe",   # the whole point of checking here
    "ftp://updates.example.com/x.exe",
    "/claudio/stable/x.exe",
    "updates.example.com/x.exe",
])
def test_a_download_url_that_is_not_absolute_https_is_refused(url):
    assert indexfile.parse(index_json(url=url)) is None


@pytest.mark.parametrize("sha", ["", "abc", "a" * 63, "a" * 65, "z" * 64])
def test_a_hash_that_is_not_a_sha256_is_refused(sha):
    assert indexfile.parse(index_json(sha256=sha)) is None


@pytest.mark.parametrize("notes", [None, "", "   "])
def test_an_index_with_no_release_notes_is_refused(notes):
    # Them being read before the decision is the point of the feature.
    assert indexfile.parse(index_json(notes=notes)) is None


@pytest.mark.parametrize("released", [
    "", "24th October 2026", "2026-13-01", "20261024", "2026-10-24T09:00:00",
])
def test_a_date_that_is_not_one_iso_day_is_refused(released):
    assert indexfile.parse(index_json(released=released)) is None


def test_a_version_that_cannot_be_read_is_refused():
    assert indexfile.parse(index_json(version="v1")) is None


@pytest.mark.parametrize("raw", [
    b"", b"{", b"not json", b"[]", b"null", b'"a string"',
    b"\xff\xfe\x00bad utf-8",
])
def test_rubbish_is_refused_without_raising(raw):
    assert indexfile.parse(raw) is None


def test_a_field_from_a_later_format_is_ignored_rather_than_fatal():
    # Which matters most to the users furthest behind, who are exactly the
    # ones this feature is for.
    read = indexfile.parse(index_json(minimumVersion="1.20.0"))
    assert read is not None and str(read.version) == "1.29.0"


def test_the_signature_file_is_named_after_the_index():
    assert indexfile.SIGNATURE_FILE_NAME == indexfile.FILE_NAME + ".sig"


# ---- the verdict ----------------------------------------------------------

def decide(theirs, ours="1.28.0", skipped=None):
    return checks.decide(version(ours), indexfile.parse(index_json(theirs)),
                         skipped)


def test_a_newer_version_is_offered():
    result = decide("1.29.0")
    assert result.verdict == checks.AVAILABLE
    assert str(result.offer.version) == "1.29.0"


def test_the_same_version_is_up_to_date():
    assert decide("1.28.0").verdict == checks.UP_TO_DATE


def test_an_older_index_is_up_to_date_rather_than_a_downgrade():
    assert decide("1.27.3").verdict == checks.UP_TO_DATE


def test_nothing_is_offered_when_the_index_could_not_be_read():
    result = checks.decide(version("1.28.0"), None, None)
    assert result.verdict == checks.COULD_NOT_CHECK and result.offer is None


def test_nothing_is_offered_when_the_running_version_cannot_be_read():
    assert decide("1.29.0", ours="unreadable").verdict == checks.COULD_NOT_CHECK


def test_a_skipped_version_is_not_mentioned_again():
    result = decide("1.29.0", skipped="1.29.0")
    assert result.verdict == checks.SKIPPED and result.offer is None


def test_the_next_version_after_a_skipped_one_is_still_offered():
    # A skip that swallowed every later version would quietly opt the user out
    # for good.
    assert decide("1.29.1", skipped="1.29.0").verdict == checks.AVAILABLE


def test_a_skip_matches_as_a_version_rather_than_as_text():
    assert decide("1.29.0", skipped="1.29.0+abc123").verdict == checks.SKIPPED


def test_an_unreadable_stored_skip_does_not_swallow_the_offer():
    assert decide("1.29.0", skipped="rubbish").verdict == checks.AVAILABLE


# ---- the sentences --------------------------------------------------------

TODAY = datetime.date(2026, 10, 24)


@pytest.mark.parametrize("days_ago,expected", [
    (0, "today"), (1, "yesterday"), (3, "three days ago"),
    (9, "last week"), (21, "three weeks ago"), (90, "three months ago"),
])
def test_an_age_reads_as_something_a_person_can_picture(days_ago, expected):
    assert phrases.age(TODAY - datetime.timedelta(days=days_ago),
                       TODAY) == expected


def test_a_release_date_in_the_future_reads_as_today():
    # An index written in another time zone can legitimately be hours ahead,
    # and a release cannot be forthcoming.
    assert phrases.age(TODAY + datetime.timedelta(days=3), TODAY) == "today"


def test_the_dialog_names_both_versions_and_what_changed():
    read = indexfile.parse(index_json(notes="Fixed the thing you reported."))
    body = phrases.confirm_body(version("1.28.0"), read, TODAY)
    assert "1.28.0" in body and "1.29.0" in body
    assert "Fixed the thing you reported." in body
    assert "closes every Claudio window" in body


def test_the_dialog_says_whether_the_conversation_comes_back_by_itself():
    read = indexfile.parse(index_json())
    resumes = phrases.confirm_body(version("1.28.0"), read, TODAY,
                                   resumes=True)
    assert "continue automatically" in resumes
    assert "Continue last conversation" not in resumes
    kept = phrases.confirm_body(version("1.28.0"), read, TODAY)
    assert "Continue last conversation" in kept


def test_a_wrong_checksum_does_not_read_as_a_failed_download():
    # A truncated download is ordinary; a complete file that hashes wrong is
    # the one case the signing scheme exists to catch.
    for outcome in FAILURES:
        assert phrases.download_failed(outcome, FOLDER) != phrases.WRONG_CHECKSUM
    assert "did not match" in phrases.WRONG_CHECKSUM


FOLDER = r"C:\Users\someone\AppData\Local\Claudio\updates"
FAILURES = (downloader.UNREACHABLE, downloader.SERVER_ERROR,
            downloader.NO_ANSWER, downloader.CONNECTION_LOST,
            downloader.NO_SPACE, downloader.CANNOT_SAVE,
            downloader.COULD_NOT_DOWNLOAD)


def test_each_failed_download_has_its_own_reason_and_says_how_to_retry():
    said = [phrases.download_failed(outcome, FOLDER) for outcome in FAILURES]
    assert len(set(said)) == len(said)
    for sentence in said:
        assert sentence.endswith(f"Press {phrases.KEY} to try again.")


def test_a_failure_to_save_names_the_folder():
    assert FOLDER in phrases.download_failed(downloader.NO_SPACE, FOLDER)
    assert FOLDER in phrases.download_failed(downloader.CANNOT_SAVE, FOLDER)
    assert FOLDER not in phrases.download_failed(downloader.NO_ANSWER, FOLDER)


def test_the_settings_sentence_names_the_skip_and_both_ways_to_check_now():
    said = phrases.settings_status(False, None, "1.29.0", TODAY)
    assert "1.29.0" in said and phrases.WHERE in said and phrases.KEY in said
    assert "has not looked yet" in said and "only when you ask" in said
    assert "each time it starts" in phrases.settings_status(True, None, "",
                                                            TODAY)


def test_no_sentence_uses_a_dash_a_screen_reader_skips():
    constants = [value for name, value in vars(phrases).items()
                 if isinstance(value, str) and not name.startswith("__")]
    read = indexfile.parse(index_json(notes="Fixed the thing you reported."))
    running = version("1.28.0")
    built = [
        phrases.confirm_title("1.29.0"),
        phrases.confirm_heading("1.29.0"),
        phrases.confirm_body(running, read, TODAY),
        phrases.confirm_body(running, read, TODAY, resumes=True),
        *(phrases.download_failed(outcome, FOLDER) for outcome in FAILURES),
        phrases.settings_status(False, TODAY, "1.29.0", TODAY),
        phrases.up_to_date(running),
        phrases.skipped("1.29.0"),
        phrases.updated(running),
        phrases.update_did_not_take(running, FOLDER),
    ]
    for sentence in constants + built:
        assert "\N{EM DASH}" not in sentence
        assert "\N{EN DASH}" not in sentence
