"""How the window answers a check the user asked for.

THE ORDER IS THE WHOLE POINT. Choosing the menu item or pressing F12 leaves a
queue of focus announcements behind it, heard as: the menu closing, the window
title, the document, the message box. An answer spoken after all of that
reaches somebody who has already tabbed on, so the first thing said goes out
BEFORE the request and takes focus with it. What comes back afterwards is
announced where the user is already parked and never moves focus again, since
a check can take seconds and taking the keyboard back then is worse than being
missed.
"""

import pytest


wx = pytest.importorskip("wx")

import screen_reader_audio  # noqa: E402
import settings  # noqa: E402
from helpers import index_json  # noqa: E402
from selfupdate import check as checks  # noqa: E402
from selfupdate import indexfile, phrases, restart  # noqa: E402
from selfupdate.versions import UpdateVersion  # noqa: E402
from ui import app_updates  # noqa: E402
from version import __version__  # noqa: E402


class FakeTranscript:
    def __init__(self):
        self.moves = []

    def focus_last(self):
        self.moves.append("conversation")

    def focus_input(self):
        self.moves.append("message box")


class FakeHistory:
    """A conversation load, finished by hand."""

    def __init__(self):
        self.waiting = []

    def when_loaded(self, callback):
        self.waiting.append(callback)

    def finish(self):
        waiting, self.waiting = self.waiting, []
        for callback in waiting:
            callback()


class FakeFrame:
    """Only what AppUpdates touches."""

    def __init__(self):
        self.said = []
        self.speakers = []
        self.status = []
        self.transcript = FakeTranscript()
        self.cwd = r"C:\projects\example"
        self.background = None
        self.shown = True
        self.session_id = None
        self.resumed_at_launch = None
        self.history = FakeHistory()
        self.in_front = True
        self.engine = None
        self.support_pages = 0

    def IsShown(self):
        return self.shown

    def GetHandle(self):
        return 12345

    def notify(self, text, speaker="System"):
        self.said.append(text)
        self.speakers.append(speaker)

    def set_status(self, text):
        self.status.append(text)

    def show_state(self):
        self.status.append("Ready")

    def open_support_page(self):
        self.support_pages += 1


class FakeTimer:
    """Stands in for wx.CallLater, which needs a wx.App and a running event
    loop. Nothing here waits on real time: the tests fire it by hand."""

    def __init__(self, _ms, fn, *args):
        self.fn, self.args, self.stopped = fn, args, False

    def Stop(self):
        self.stopped = True

    def fire(self):
        self.fn(*self.args)


@pytest.fixture
def updates(monkeypatch):
    monkeypatch.setattr(wx, "CallLater", FakeTimer)
    # Nothing here runs an event loop, so what would wait for the next turn
    # of it runs at once.
    monkeypatch.setattr(wx, "CallAfter", lambda fn, *args: fn(*args))
    monkeypatch.setattr(app_updates.chrome, "behind_a_modal",
                        lambda _frame: False)
    frame = FakeFrame()
    return app_updates.AppUpdates(frame), frame


class FakeEngine:
    def __init__(self, busy):
        self.busy = busy

    def is_busy(self):
        return self.busy


def index(version="1.29.0"):
    return indexfile.parse(index_json(version))


def test_a_check_that_answers_normally_says_one_sentence_not_two(
        updates, monkeypatch):
    """A check answers in 50 to 100 ms, and a screen reader can drop one of
    two notifications raised together, so a "still checking" line said up
    front can cost the answer. It is on a timer the answer cancels instead."""
    asked, frame = updates
    started = []
    monkeypatch.setattr(asked, "_start_check",
                        lambda **kw: started.append(kw))
    asked._check_now()
    assert frame.said == [] and started == [{"asked": True}]
    progress = asked._progress

    asked._checked(checks.CheckResult(checks.UP_TO_DATE, index("1.0.0")),
                   UpdateVersion.parse("1.28.0"), asked=True)
    assert frame.said == [phrases.up_to_date(UpdateVersion.parse("1.28.0"))]
    assert frame.transcript.moves == ["conversation"]
    assert progress.stopped


def test_a_slow_check_says_it_is_still_running(updates, monkeypatch):
    asked, frame = updates
    monkeypatch.setattr(asked, "_start_check", lambda **kw: None)
    asked._check_now()
    # What the timer fires. Nothing has answered, so it stands.
    asked._progress.fire()
    assert frame.said == [phrases.CHECKING]
    assert frame.transcript.moves == ["conversation"]

    asked._checked(checks.CheckResult(checks.COULD_NOT_CHECK),
                   UpdateVersion.parse("1.28.0"), asked=True)
    assert frame.said == [phrases.CHECKING, phrases.COULD_NOT_CHECK]
    # ONCE PER REQUEST: the late answer leaves focus where it is.
    assert frame.transcript.moves == ["conversation"]


def test_every_sentence_is_written_under_this_features_own_heading(updates):
    """Claude Code has an update check of its own writing into the same
    conversation, and the two read almost alike. What the Responses only
    filter keeps is pinned in test_chat_model.py."""
    from chat import model

    asked, frame = updates
    asked._write("anything")
    assert frame.speakers == [app_updates.SPEAKER]
    assert app_updates.SPEAKER in model.SPEAKERS


def test_the_menu_item_does_nothing_inside_the_menus_own_teardown(
        updates, monkeypatch):
    """A menu item runs its handler while Windows is still unwinding menu
    mode, which then hands focus back to the window, so anything said from in
    there arrives behind it. The work has to wait a turn of the event loop."""
    asked, frame = updates
    deferred = []
    monkeypatch.setattr(wx, "CallAfter",
                        lambda fn, *a, **k: deferred.append(fn))

    asked.on_check()

    assert frame.said == [] and frame.transcript.moves == []
    assert deferred == [asked._check_now]


def test_a_failed_check_the_user_asked_for_still_says_so(updates):
    asked, frame = updates
    asked._checked(checks.CheckResult(checks.COULD_NOT_CHECK),
                   UpdateVersion.parse("1.28.0"), asked=True)
    assert frame.said == [phrases.COULD_NOT_CHECK]


def test_an_automatic_check_says_nothing_it_cannot_act_on(updates):
    asked, frame = updates
    for verdict in (checks.COULD_NOT_CHECK, checks.UP_TO_DATE, checks.SKIPPED):
        asked._checked(checks.CheckResult(verdict, index()),
                       UpdateVersion.parse("1.28.0"), asked=False)
    assert frame.said == []
    assert frame.transcript.moves == []


def test_a_skipped_version_is_offered_when_the_user_asks(updates, monkeypatch):
    asked, frame = updates
    decided = []
    monkeypatch.setattr(asked, "_decide", decided.append)
    skipped = index()
    asked._checked(checks.CheckResult(checks.SKIPPED, skipped),
                   UpdateVersion.parse("1.28.0"), asked=True)
    assert decided == [skipped]
    assert frame.said == []


def settled(asked, monkeypatch):
    """The window has opened and had its say; the decision is recorded
    rather than shown."""
    decided = []
    monkeypatch.setattr(asked, "_decide", decided.append)
    asked._settled = True
    return decided


def test_the_start_up_check_asks_in_the_window_and_says_nothing(
        updates, monkeypatch):
    """A notice or a spoken line is gone before a screen reader user can act
    on it, so a version found unasked opens the decision instead."""
    asked, frame = updates
    decided = settled(asked, monkeypatch)
    found = index()
    asked._checked(checks.CheckResult(checks.AVAILABLE, found),
                   UpdateVersion.parse("1.28.0"), asked=False)
    assert decided == [found]
    assert frame.said == [] and frame.transcript.moves == []


@pytest.mark.parametrize("not_ready", ["behind", "busy", "unsettled"])
def test_the_question_waits_until_the_window_is_ready(updates, monkeypatch,
                                                      not_ready):
    """Never over another program, over a reply that installing would end,
    or over the welcome still being read."""
    asked, frame = updates
    decided = settled(asked, monkeypatch)
    if not_ready == "behind":
        frame.in_front = False
    elif not_ready == "busy":
        frame.engine = FakeEngine(busy=True)
    else:
        asked._settled = False
    asked._checked(checks.CheckResult(checks.AVAILABLE, index()),
                   UpdateVersion.parse("1.28.0"), asked=False)
    assert decided == []

    frame.in_front, frame.engine, asked._settled = True, None, True
    asked.ask_waiting()
    assert len(decided) == 1
    # Asked once: Later leaves it to F12, not to the next activation.
    asked.ask_waiting()
    assert len(decided) == 1


def test_the_question_waits_while_another_dialog_is_open(updates,
                                                         monkeypatch):
    asked, _frame = updates
    decided = settled(asked, monkeypatch)
    monkeypatch.setattr(app_updates.chrome, "behind_a_modal",
                        lambda _frame: True)
    asked._checked(checks.CheckResult(checks.AVAILABLE, index()),
                   UpdateVersion.parse("1.28.0"), asked=False)
    assert decided == []


def test_a_start_up_check_that_could_not_connect_tries_once_more(updates):
    """Started at sign-in, a window can come up before the network does."""
    asked, frame = updates
    asked._checked(checks.CheckResult(checks.COULD_NOT_CHECK),
                   UpdateVersion.parse("1.28.0"), asked=False)
    assert asked._retry is not None
    asked._retry = None
    asked._checked(checks.CheckResult(checks.COULD_NOT_CHECK),
                   UpdateVersion.parse("1.28.0"), asked=False, retrying=True)
    assert asked._retry is None
    assert frame.said == []


def test_a_window_opened_beside_another_does_not_check(updates):
    asked, frame = updates
    asked._checked(app_updates._NOT_STARTING, UpdateVersion.parse("1.28.0"),
                   asked=False)
    assert asked.offer is None and frame.said == [] and not asked.busy


@pytest.mark.parametrize("saved,expected", [
    ({}, True),
    ({"app_update_days": 0}, False),
    ({"app_update_days": 7}, True),
    ({"app_update_days": 0, "app_update_at_start": True}, True),
    ({"app_update_at_start": False}, False),
])
def test_whether_claudio_checks_at_start(saved, expected):
    # A settings file from before the switch carries a schedule, where 0 was
    # "only when I ask".
    assert app_updates.checks_at_start(saved) is expected


@pytest.mark.parametrize("verdict, answer", [
    (checks.UP_TO_DATE, phrases.up_to_date(UpdateVersion.parse(__version__))),
    (checks.COULD_NOT_CHECK, phrases.COULD_NOT_CHECK),
])
def test_asking_during_the_start_up_check_gets_its_answer(
        updates, monkeypatch, verdict, answer):
    asked, frame = updates
    monkeypatch.setattr(app_updates, "run_off_ui", lambda *a, **k: None)
    asked._start_check(asked=False)
    asked._check_now()
    assert frame.said == [phrases.ALREADY_CHECKING]
    asked._checked(checks.CheckResult(verdict), running(), False)
    assert frame.said == [phrases.ALREADY_CHECKING, answer]


def test_asking_during_a_check_that_would_not_start_starts_one(
        updates, monkeypatch):
    """A window opened beside another finds it has nothing to check, which is
    no answer to somebody who asked."""
    asked, _frame = updates
    work = []
    monkeypatch.setattr(app_updates, "run_off_ui",
                        lambda job, *a, **k: work.append(job))
    asked._start_check(asked=False)
    asked._check_now()
    asked._checked(app_updates._NOT_STARTING, running(), False)
    assert len(work) == 2 and asked.busy


def test_an_offer_already_answered_is_not_asked_again(updates, monkeypatch):
    asked, _frame = updates
    monkeypatch.setattr(app_updates, "AppUpdateDialog",
                        lambda *_a: type("Dialog", (FakeDialog,), {
                            "ShowModal": lambda self: wx.ID_CANCEL,
                            "Destroy": lambda self: None})())
    asked._waiting_offer = asked.offer = index()
    asked._check_now()
    assert asked._waiting_offer is None
    # Later keeps the offer itself, for the next F12.
    assert asked.offer is not None


def test_asking_twice_while_one_is_running_starts_only_one(updates):
    asked, frame = updates
    asked.busy = True
    asked._check_now()
    assert frame.said == [phrases.ALREADY_CHECKING]


def test_a_closed_window_is_not_touched_by_an_answer_that_arrives_late(
        updates):
    asked, frame = updates
    asked.close()
    # The check runs on a worker thread, so its result can land after the
    # window has closed. A closing frame still answers True to bool until wx
    # deletes it at the next idle, so `close` dropping the frame is the guard.
    asked._checked(checks.CheckResult(checks.AVAILABLE, index()),
                   UpdateVersion.parse("1.28.0"), asked=True)
    assert frame.said == []


def test_a_background_window_restarts_as_the_background(updates):
    asked, frame = updates
    frame.background = object()
    frame.IsShown = lambda: True
    assert asked._restart_arguments() == ["--tray", "--assistant"]
    frame.IsShown = lambda: False
    assert asked._restart_arguments() == ["--tray"]


def test_a_project_window_restarts_on_its_own_folder(updates):
    asked, frame = updates
    assert asked._restart_arguments() == ["--folder", frame.cwd]


def test_a_window_with_a_conversation_restarts_in_it(updates):
    asked, frame = updates
    frame.session_id = "1b671a64-40d5-491e-99b0-da01ff1f3341"
    assert asked._restart_arguments() == [
        "--folder", frame.cwd, "--resume", frame.session_id]


def test_the_restart_arguments_read_back_as_they_were_written(updates):
    asked, frame = updates
    frame.session_id = "1b671a64-40d5-491e-99b0-da01ff1f3341"
    argv = asked._restart_arguments()
    assert restart.folder_argument(argv) == frame.cwd
    assert restart.resume_argument(argv) == frame.session_id
    assert restart.resume_argument(["--folder", frame.cwd]) is None


def test_the_launch_check_waits_for_a_conversation_still_loading(updates):
    """The load ends by announcing itself, and a dialog opened in the same
    moment cuts that off."""
    asked, frame = updates
    asked.start()
    assert asked._settle is None
    frame.history.finish()
    assert asked._settle is not None


def test_an_update_that_took_is_told_by_its_own_dialog(updates,
                                                       monkeypatch):
    """Not a line before the welcome: the dialog, once the window has
    settled, with the request for support."""
    asked, frame = updates
    monkeypatch.setattr(app_updates.restart, "surface", lambda _handle: True)
    monkeypatch.setattr(app_updates, "_discard_downloads", lambda: None)
    shown = []
    monkeypatch.setattr(asked, "_show_updated", shown.append)
    restarted_after(f"{__version__}|{INSTALLER}")
    assert asked.launch_report() == ""
    asked.ask_waiting()
    assert shown == []
    asked._settled = True
    asked.ask_waiting()
    assert shown == [running()]
    assert frame.said == []


def test_the_updated_dialog_names_the_version_and_asks_for_support():
    text = phrases.updated("1.29.0")
    assert text.startswith("Claudio is now version 1.29.0.")
    assert phrases.SUPPORT_TEXT in text


def test_the_launch_report_is_given_once(updates, monkeypatch):
    asked, _frame = updates
    monkeypatch.setattr(app_updates.restart, "surface", lambda _handle: True)
    monkeypatch.setattr(app_updates, "_discard_downloads", lambda: None)
    restarted_after(f"{__version__}|{INSTALLER}")
    asked.launch_report()
    assert asked._updated_to == running()
    asked._updated_to = None
    asked.launch_report()
    assert asked._updated_to is None


def test_no_update_means_no_launch_report(updates):
    asked, _frame = updates
    restarted_after("")
    assert asked.launch_report() == ""


# ---- what only a real update finds ----------------------------------------
#
# Each rule below concerns a real update against a live server: a reader still
# speaking when the next line arrives, a download failing part way, Restart
# Manager closing the window and reopening it behind. None is visible from the
# code.

INSTALLER = r"C:\updates\Claudio-Setup-1.29.0.exe"


class FakeDialog:
    """The decision dialog once Install has been pressed, as AppUpdates sees
    it. `stages` holds the lines said, and `steps` the same lines with the
    control changes between them, in the order they happened."""

    def __init__(self):
        self.stages = []
        self.steps = []
        self.cancelled = False

    def say(self, sentence):
        self.stages.append(sentence)
        self.steps.append(sentence)

    def offer_close(self):
        self.steps.append("close")

    def nothing_left_to_do(self):
        self.steps.append("emptied")


class FakeReader:
    """The screen reader's audio meter. `finished` is what the real
    `has_been_spoken` works out from the peak meter, and the tests set it
    rather than waiting on a second of real silence."""

    def __init__(self):
        self.last_sound = 0.0
        self.finished = False
        self.started = 0
        self.stopped = 0

    def start(self):
        self.started += 1

    def stop(self):
        self.stopped += 1


@pytest.fixture
def reader(monkeypatch):
    fake = FakeReader()
    monkeypatch.setattr(screen_reader_audio, "listener", lambda: fake)
    monkeypatch.setattr(screen_reader_audio, "has_been_spoken",
                        lambda listener, *args: listener.finished)
    return fake


def read_it_all_out(asked, reader):
    """Let the reader finish every line it has been handed, which is what
    releases the one behind it."""
    reader.finished = True
    while asked._spoken._waiting._timer is not None:
        asked._spoken._waiting._timer.fire()


def running():
    return UpdateVersion.parse(__version__)


def test_the_warning_that_claudio_will_close_is_said_before_the_installer(
        updates, reader, monkeypatch):
    """Said afterwards it is never heard: Restart Manager closes the window
    within a second, focus moves on, and the reader abandons the sentence
    mid-word. Holding the warning until the installer has started, so as not
    to promise something that then fails to start, loses it entirely."""
    asked, frame = updates
    asked.dialog = FakeDialog()
    started = []
    monkeypatch.setattr(asked, "_start_installer",
                        lambda *args: started.append(args))

    asked._downloaded(index(), app_updates.downloader.READY, INSTALLER)

    assert phrases.INSTALLING in frame.said
    assert asked.dialog.steps == ["emptied"]
    # Whatever the reader said as focus left the controls, heard.
    reader.finished = True
    asked._spoken._waiting._timer.fire()
    reader.finished = False
    assert phrases.READY_STAGE in asked.dialog.stages
    # NOT ON A TIMER. The installer waits until the reader has finished the
    # sentence, however fast or slow it is set to speak.
    asked._spoken._waiting._timer.fire()
    assert started == []

    read_it_all_out(asked, reader)
    assert started
    # Nothing is left to press under a sentence saying the app will close
    # itself, so the controls go BEFORE it is said.
    assert asked.dialog.steps == ["emptied", phrases.READY_STAGE]
    # And the meter is let go: nothing polls the audio system afterwards.
    assert reader.stopped == 1


@pytest.fixture
def downloads(monkeypatch):
    started = []
    monkeypatch.setattr(app_updates, "run_off_ui",
                        lambda work, *args, **kwargs: started.append(work))
    monkeypatch.setattr(app_updates.paths, "updates_dir", lambda: "updates")
    return started


def test_the_download_waits_until_downloading_has_been_said(
        updates, reader, downloads):
    """Started alongside the sentence, a fast download fills the bar first,
    and the reader reports it racing to 100 per cent before it says what is
    downloading."""
    asked, _frame = updates
    asked.dialog = FakeDialog()

    asked._install(index())
    assert downloads == []

    read_it_all_out(asked, reader)
    assert asked.dialog.stages == [phrases.DOWNLOADING]
    assert len(downloads) == 1


def test_a_cancel_while_downloading_is_said_downloads_nothing(
        updates, reader, downloads):
    asked, frame = updates
    asked.dialog = FakeDialog()

    asked._install(index())
    asked.dialog.cancelled = True
    read_it_all_out(asked, reader)

    assert downloads == []
    assert asked.busy is False
    assert frame.said[-1] == phrases.CANCELLED_DOWNLOAD


def test_a_line_is_not_cut_off_by_the_one_behind_it(updates, reader,
                                                    monkeypatch):
    """A line handed over while the reader is still on the last one cuts it
    off mid-word: "Checking the download" is heard as "Check", and the
    warning behind it is lost altogether."""
    asked, _frame = updates
    asked.dialog = FakeDialog()
    monkeypatch.setattr(asked, "_start_installer", lambda *args: None)

    asked._checking()
    assert asked.dialog.stages == [phrases.CHECKING_STAGE]

    # The hash takes under a second, so this arrives while the line above is
    # still being read.
    asked._downloaded(index(), app_updates.downloader.READY, INSTALLER)
    asked._spoken._waiting._timer.fire()
    assert asked.dialog.stages == [phrases.CHECKING_STAGE]

    read_it_all_out(asked, reader)
    assert asked.dialog.stages == [phrases.CHECKING_STAGE, phrases.READY_STAGE]


def test_a_cancel_while_the_warning_is_being_read_does_not_install(
        updates, reader, monkeypatch):
    """Cancel stays on screen until the controls are taken away, which can
    be after the checksum has come back. A press in between is a cancel: the
    file is on disk by then, but acting on what the button says cannot turn
    into an install."""
    asked, frame = updates
    asked.dialog = FakeDialog()
    started = []
    monkeypatch.setattr(asked, "_start_installer",
                        lambda *args: started.append(args))

    asked._downloaded(index(), app_updates.downloader.READY, INSTALLER)
    # What `_decide` records as the dialog closes.
    asked._cancelled = True
    read_it_all_out(asked, reader)

    assert started == []
    assert frame.said[-1] == phrases.CANCELLED_DOWNLOAD


def test_a_cancelled_update_does_not_go_on_in_the_next_dialog(
        updates, reader, monkeypatch):
    """Cancelled while "Checking the download" is still being read, and F12
    pressed before the line ends: the first attempt must not empty the second
    dialog, or start the installer from it."""
    asked, frame = updates
    started, opened = [], []
    monkeypatch.setattr(asked, "_start_installer",
                        lambda *args: started.append(args))

    class Dialog(FakeDialog):
        def __init__(self, *_args):
            super().__init__()
            opened.append(self)

        def ShowModal(self):
            if len(opened) == 1:
                asked._checking()
                asked._downloaded(index(), app_updates.downloader.READY,
                                  INSTALLER)
                self.cancelled = True
            else:
                read_it_all_out(asked, reader)
            return wx.ID_CANCEL

        def Destroy(self):
            pass

    monkeypatch.setattr(app_updates, "AppUpdateDialog", Dialog)
    asked._decide(index())
    assert frame.said[-1] == phrases.CANCELLED_DOWNLOAD
    asked._decide(index())
    assert started == [] and opened[1].steps == []


def test_a_failed_download_throws_the_held_offer_away(updates, reader):
    """`_check_now` opens the decision straight from a remembered offer, so
    keeping one after a failure asks for the same URL on every press and only
    a restart escapes it. A republished index could never reach a running
    Claudio."""
    asked, frame = updates
    asked.offer = index()
    asked.dialog = FakeDialog()

    asked._downloaded(index(), app_updates.downloader.CONNECTION_LOST, None)

    assert asked.offer is None
    said = phrases.download_failed(app_updates.downloader.CONNECTION_LOST,
                                   app_updates.paths.updates_dir())
    assert frame.said == [said]
    # Close is announced first, so the reason is the last thing heard.
    read_it_all_out(asked, reader)
    assert asked.dialog.steps == ["close", said]


def test_a_cancelled_download_is_not_reported_as_a_failure(updates):
    # Nothing went wrong, so the offer stands and the next press finds it.
    asked, frame = updates
    asked.offer = index()
    asked._downloaded(index(), app_updates.downloader.CANCELLED, None)
    assert asked.offer is not None
    assert frame.said == [phrases.CANCELLED_DOWNLOAD]


def restarted_after(record):
    """settings.json as the launch after an install that this process
    started would find it."""
    settings.APP_UPDATE_INSTALLING.save(record)


def test_the_downloaded_installer_is_thrown_away_only_once_it_has_landed(
        updates, monkeypatch):
    """Every other path has to keep it, because a failed install tells the
    user to run the file by hand. Nobody deleting it at all costs an installer's
    worth of disk per release, for ever."""
    asked, _frame = updates
    removed = []
    monkeypatch.setattr(app_updates.shutil, "rmtree",
                        lambda folder, **kw: removed.append(folder))
    monkeypatch.setattr(app_updates.paths, "updates_dir", lambda: r"C:\u")
    monkeypatch.setattr(app_updates.os.path, "isdir", lambda _path: False)
    monkeypatch.setattr(app_updates.restart, "surface", lambda _handle: True)

    restarted_after(f"{__version__}|{INSTALLER}")
    asked.launch_report()
    assert removed == [r"C:\u"]

    # The same restart, still on the old version: the file is the way out.
    removed.clear()
    restarted_after(f"99.0.0|{INSTALLER}")
    asked.launch_report()
    assert removed == []


def test_the_window_comes_back_to_the_front_after_its_own_installer(
        updates, monkeypatch):
    """Restart Manager reopens Claudio, but the foreground has moved on and
    Windows will not hand it to a process that did not ask, so it returns
    behind whatever the user turned to. A screen reader drops events from a
    background window, so the sentence below would not be heard either."""
    asked, frame = updates
    surfaced = []
    monkeypatch.setattr(app_updates.restart, "surface",
                        lambda handle: surfaced.append(handle))
    monkeypatch.setattr(app_updates, "_discard_downloads", lambda: None)
    restarted_after(f"{__version__}|{INSTALLER}")

    asked.launch_report()
    assert surfaced == [frame.GetHandle()]


def test_a_hidden_background_window_is_not_put_in_front_of_anybody(
        updates, monkeypatch):
    # It is the tray icon, the Project Launcher and the voice, not somewhere
    # to put the user.
    asked, frame = updates
    frame.shown = False
    surfaced = []
    monkeypatch.setattr(app_updates.restart, "surface",
                        lambda handle: surfaced.append(handle))
    asked._surface()
    assert surfaced == []
