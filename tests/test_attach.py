"""Attach file: the mentions put in the message box, in the forms Claude Code
2.1.310 attaches."""

import asyncio
import os
import sys
import threading

import pytest

import attach
from helpers import windows_only


UI_FOLDER = os.path.join("Project", "ui", "")
PROJECT = r"C:\Users\me\Projects\App"


@windows_only
def test_a_file_in_the_project_is_named_from_the_project():
    assert attach.mention(PROJECT + r"\src\main.py", PROJECT) == r"@src\main.py"


@windows_only
def test_the_project_folder_is_matched_whatever_the_case():
    assert attach.mention(r"c:\users\ME\projects\app\a.txt", PROJECT) == "@a.txt"


@windows_only
def test_a_file_elsewhere_keeps_its_whole_path():
    assert (attach.mention(r"C:\Users\me\Pictures\cat.png", PROJECT)
            == r"@C:\Users\me\Pictures\cat.png")


@windows_only
def test_a_folder_that_only_starts_like_the_project_is_elsewhere():
    assert (attach.mention(r"C:\Users\me\Projects\AppOld\a.txt", PROJECT)
            == r"@C:\Users\me\Projects\AppOld\a.txt")


@windows_only
def test_another_drive_keeps_its_whole_path():
    assert attach.mention(r"D:\photo.jpg", PROJECT) == r"@D:\photo.jpg"


@windows_only
def test_a_space_is_quoted():
    assert (attach.mention(r"C:\Users\me\My Pictures\a cat.png", PROJECT)
            == r'@"C:\Users\me\My Pictures\a cat.png"')
    assert attach.mention(PROJECT + r"\read me.md", PROJECT) == '@"read me.md"'


@windows_only
def test_mentions_go_at_the_end_with_a_space_to_type_after():
    files = [PROJECT + r"\a.txt", PROJECT + r"\b.txt"]
    assert attach.appended("", files, PROJECT) == "@a.txt @b.txt "
    assert attach.appended("look at", files[:1], PROJECT) == "look at @a.txt "
    assert attach.appended("look at\n", files[:1], PROJECT) == "look at\n@a.txt "


@windows_only
def test_what_is_said():
    assert attach.spoken([r"C:\x\cat.png"]) == "Inserted cat.png."
    assert (attach.spoken([r"C:\x\a.txt", r"C:\x\b.txt"])
            == "Inserted 2 files: a.txt, b.txt.")


@windows_only
def test_a_search_result_is_listed_name_first():
    assert attach.row("Project/ui/main_frame.py") == r"main_frame.py, in Project\ui"
    assert attach.row("README.md") == "README.md"
    assert attach.row("Project/ui\\") == r"ui folder, in Project"
    assert attach.row("docs\\") == "docs folder"


# The same cases on a Mac, where paths have no drive and use forward slashes.
posix_only = pytest.mark.skipif(sys.platform == "win32",
                                reason="Mac and Linux paths")
POSIX_PROJECT = "/Users/me/Projects/App"


@posix_only
def test_a_mac_file_in_the_project_is_named_from_the_project():
    assert (attach.mention(POSIX_PROJECT + "/src/main.py", POSIX_PROJECT)
            == "@src/main.py")


@posix_only
def test_a_mac_file_elsewhere_keeps_its_whole_path_and_a_space_is_quoted():
    assert (attach.mention("/Users/me/Projects/AppOld/a.txt", POSIX_PROJECT)
            == "@/Users/me/Projects/AppOld/a.txt")
    assert (attach.mention("/Users/me/My Pictures/a cat.png", POSIX_PROJECT)
            == '@"/Users/me/My Pictures/a cat.png"')


@posix_only
def test_a_mac_search_result_is_listed_name_first_and_said_by_name():
    assert attach.row("Project/ui/main_frame.py") == "main_frame.py, in Project/ui"
    assert attach.spoken(["/x/cat.png"]) == "Inserted cat.png."


def test_a_folder_result_ends_in_a_separator_either_way():
    assert attach.is_folder("docs\\") and attach.is_folder("Project/ui/")
    assert not attach.is_folder("Project/ui/tray.py")
    assert attach.native("Project/ui/") == UI_FOLDER


def test_the_count():
    assert attach.counted(0) == "No matches."
    assert attach.counted(1) == "1 match."
    assert attach.counted(15) == "15 matches."


def test_the_engine_asks_with_forward_slashes_and_answers_the_paths(
        running_engine):
    asked = []

    async def control(request, timeout=None):
        asked.append(request)
        return {"suggestions": [{"path": "Project/ui/tray.py"},
                                {"path": "Project/ui\\", "score": 1},
                                {"score": 2}],
                "cwd": PROJECT}

    running_engine._control = control
    paths = running_engine.suggest_files(UI_FOLDER).result(5)
    assert asked == [{"subtype": "file_suggestions", "query": "Project/ui/"}]
    assert paths == ["Project/ui/tray.py", "Project/ui\\"]
    assert running_engine._requests == set()


def test_a_refusal_answers_with_the_clis_words(running_engine):
    from engine import ControlRequestFailed

    async def control(request, timeout=None):
        raise ControlRequestFailed("Claude Code did not answer.")

    running_engine._control = control
    with pytest.raises(ControlRequestFailed, match="did not answer"):
        running_engine.suggest_files("x").result(5)


def test_an_unexpected_failure_is_logged_and_answered_as_a_refusal(
        running_engine):
    from engine import ControlRequestFailed

    logged = []
    running_engine._log_event = lambda name, **fields: logged.append(name)

    async def control(request, timeout=None):
        return {"suggestions": None}

    running_engine._control = control
    with pytest.raises(ControlRequestFailed):
        running_engine.suggest_files("x").result(5)
    assert logged == ["file_suggestions_error"]


def test_a_request_still_out_is_answered_when_the_engine_stops(
        running_engine):
    from engine import STOPPED, ControlRequestFailed

    release = threading.Event()

    async def control(request, timeout=None):
        await asyncio.get_running_loop().run_in_executor(None, release.wait)
        return {"suggestions": [{"path": "late.txt"}]}

    running_engine._control = control
    answer = running_engine.suggest_files("x")
    running_engine.client = None    # shutdown then only stops the loop
    running_engine.shutdown()
    with pytest.raises(ControlRequestFailed, match=STOPPED):
        answer.result(5)
    release.set()
    # Shutdown stops the loop from a task of its own. The fixture's stop,
    # landing first, would leave that task never run.
    running_engine._thread.join(5)
    assert not running_engine._thread.is_alive()


def test_the_engine_says_when_claude_is_not_running():
    from engine import ControlRequestFailed, Engine

    events = []
    answer = Engine(events.append, permission_handler=None).suggest_files("x")
    with pytest.raises(ControlRequestFailed, match="Claude is not running."):
        answer.result(0)
    assert events == []
