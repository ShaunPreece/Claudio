"""What Check for Claude Code updates does with each answer, how the update
reaches its window, and what the installation report is given. No wx window
is built: the windows are stand-ins that record what they were told."""

from types import SimpleNamespace

import pytest

import updater
from helpers import Inline
from ui import claude_updates


class FakeWindow:
    def __init__(self, parent, on_install, on_details, on_wait):
        self.on_install, self.on_details = on_install, on_details
        self.title = "Checking for Claude Code update"
        self.text = ""
        self.install_label = None
        self.details = False
        self.running = False
        self.said = []
        self.ended = None
        # Run while the window is "up", to press its buttons.
        self.while_open = []

    def ShowModal(self):
        for act in self.while_open:
            act(self)

    def Destroy(self):
        pass

    def EndModal(self, code):
        self.ended = code

    def say(self, sentence):
        self.said.append(sentence)

    def offer(self, title, text, install_label, details=False):
        self.title, self.text = title, text
        self.install_label, self.details = install_label, details

    def answer(self, title, text, details=False):
        self.offer(title, text, None, details)

    def start_running(self, text):
        self.running, self.text = True, text

    def show_running(self, text):
        self.text = text

    def finish(self, title, text, details=False):
        self.running = False
        self.answer(title, text, details)


class Spoken:
    """SpokenSteps without the reader wait: every step happens at once."""

    def __init__(self, target):
        self.target = target

    def say(self, sentence, then=None):
        self.change(lambda dialog: dialog.say(sentence), then)

    def change(self, show, then=None):
        if self.target() is not None:
            show(self.target())
        if then is not None:
            then()

    def close(self):
        pass


@pytest.fixture
def updates(monkeypatch):
    opened, while_open = [], []

    def window(*args, **kwargs):
        made = FakeWindow(*args, **kwargs)
        made.while_open = while_open
        opened.append(made)
        return made

    monkeypatch.setattr(claude_updates, "ClaudeUpdateDialog", window)
    monkeypatch.setattr(claude_updates.wx, "CallLater",
                        lambda *_args: SimpleNamespace(Stop=lambda: None))
    written = []
    frame = SimpleNamespace(
        notify=lambda text, *_: written.append(text),
        set_status=lambda _text: None, show_state=lambda: None,
        transcript=SimpleNamespace(focus_input=lambda: None))
    made = claude_updates.ClaudeUpdates(frame)
    made._spoken = Spoken(lambda: made.dialog)
    return SimpleNamespace(made=made, opened=opened, while_open=while_open,
                           written=written)


@pytest.fixture
def window(updates):
    """The update window, open on the check."""
    updates.made.dialog = FakeWindow(None, updates.made._install_pressed,
                                     None, None)
    return updates.made.dialog


def answer(updates, current, check, method="winget"):
    updates.made._show_answer(current, method, check)


def test_up_to_date_offers_nothing_to_install(updates, window):
    answer(updates, "2.1.300", updater.UpdateCheck(updater.CURRENT))
    assert window.title == "Claude Code is up to date"
    assert "2.1.300" in window.text
    assert window.install_label is None
    assert window.said == [window.text]


def test_an_update_is_offered_with_both_versions(updates, window):
    answer(updates, "2.1.275",
           updater.UpdateCheck(updater.AVAILABLE, "2.1.300"), "native")
    assert window.title == "Claude Code 2.1.300 is available"
    assert window.install_label == "&Install"
    assert "2.1.275" in window.text and "2.1.300" in window.text


@pytest.mark.skipif(not updater.LOCKED_WHILE_RUNNING,
                    reason="no install method here is locked while Claude runs")
def test_an_update_locked_while_claude_runs_says_it_pauses(updates, window):
    answer(updates, "2.1.275",
           updater.UpdateCheck(updater.AVAILABLE, "2.1.300"),
           updater.LOCKED_WHILE_RUNNING[0])
    assert "pauses Claude in every Claudio window" in window.text


def test_an_update_that_installs_alongside_says_nothing_pauses(updates,
                                                               window):
    answer(updates, "2.1.275",
           updater.UpdateCheck(updater.AVAILABLE, "2.1.300"), "native")
    assert "next time Claude starts" in window.text
    assert "pauses" not in window.text


def test_a_native_install_that_updates_itself_has_nothing_to_check(
        updates, window):
    answer(updates, "2.1.300", updater.UpdateCheck(updater.SELF_UPDATING),
           "native")
    assert window.title == "Claude Code updates itself"
    assert "2.1.300" in window.text
    assert window.install_label is None


def test_an_unanswered_check_is_never_up_to_date(updates, window):
    answer(updates, "2.1.275", updater.UpdateCheck(updater.UNKNOWN))
    assert window.install_label == "&Update anyway"
    assert window.details
    assert "NOT mean you are up to date" in window.text


def test_install_runs_the_update_in_the_window(updates, window, monkeypatch):
    started = []
    monkeypatch.setattr(updates.made, "start_update",
                        lambda: started.append(1))
    answer(updates, "2.1.275",
           updater.UpdateCheck(updater.AVAILABLE, "2.1.300"))
    window.on_install()
    assert started == [1] and window.ended is None


@pytest.fixture
def missing(updates, monkeypatch):
    """A check that finds no Claude Code."""
    monkeypatch.setattr(claude_updates, "run_off_ui", Inline())
    monkeypatch.setattr(updater, "installed_version", lambda: None)
    monkeypatch.setattr(updater, "doctor_summary", lambda: [])
    monkeypatch.setattr(updater, "detect_install_method",
                        lambda doctor=None: None)
    monkeypatch.setattr(updater, "check_for_update",
                        lambda doctor=None, version=None:
                        updater.UpdateCheck(updater.UNKNOWN))
    installs = []
    monkeypatch.setattr(updates.made, "_install", lambda: installs.append(1))
    return installs


def test_a_missing_claude_code_is_offered_in_the_window(updates, missing):
    updates.while_open.append(lambda w: w.on_install())
    updates.made._check_now()
    window = updates.opened[0]
    assert window.title == "Claude Code is not installed"
    assert window.install_label == "&Install Claude Code"
    # The installer has a window of its own, so this one closes first.
    assert window.ended is not None and missing == [1]


def test_turning_the_install_down_says_how_to_get_it_later(updates, missing):
    updates.made._check_now()
    assert missing == []
    assert updates.written == [claude_updates.NOT_INSTALLED]


def test_a_check_that_falls_over_is_never_up_to_date(updates, monkeypatch):
    def broken():
        raise OSError("no installer answered")

    monkeypatch.setattr(claude_updates, "run_off_ui", Inline())
    monkeypatch.setattr(updater, "installed_version", broken)
    updates.made._check_now()
    window = updates.opened[0]
    assert "NOT mean you are up to date" in window.text
    assert window.details


def test_the_check_answers_only_a_window_still_open(updates, monkeypatch):
    """The window is the check's owner, so an answer arriving after it has
    closed changes nothing."""
    inline = Inline()
    monkeypatch.setattr(claude_updates, "run_off_ui", inline)
    monkeypatch.setattr(updater, "installed_version", lambda: "2.1.300")
    monkeypatch.setattr(updater, "doctor_summary", lambda: [])
    monkeypatch.setattr(updater, "detect_install_method",
                        lambda doctor=None: "winget")
    monkeypatch.setattr(updater, "check_for_update",
                        lambda doctor=None, version=None:
                        updater.UpdateCheck(updater.CURRENT))
    updates.made._check_now()
    assert inline.owners == [updates.opened[0]]
    assert updates.made.dialog is None


def test_a_failed_update_offers_details_and_says_why(updates, window):
    made = updates.made
    made.updating = True
    outcome = claude_updates._outcome_text(
        False, "exit code 1603", "2.1.275", "2.1.275", interrupted=False)
    message = outcome[2]
    made._update_done(outcome, False, [])
    assert not made.updating
    assert window.title == "Claude Code update failed" and window.details
    assert window.said[-1] == message
    # What the updater printed is the log's, never the window's.
    assert "1603" not in message
    # The window's copy goes when it closes; the conversation keeps one.
    assert updates.written == [message]


def test_a_finished_update_has_no_details(updates, window):
    updates.made._update_done(
        (True, "Claude Code updated", "Updated."), False, [])
    assert window.title == "Claude Code updated" and not window.details


def test_details_gets_what_the_check_found(updates, window, monkeypatch):
    shown = []
    monkeypatch.setattr(updates.made, "show_report",
                        lambda *args: shown.append(args))
    check = updater.UpdateCheck(updater.UNKNOWN)
    answer(updates, "2.1.275", check)
    updates.made.show_details()
    assert shown == [(window, "2.1.275", check)]


def test_the_report_is_the_installation_report(updates, monkeypatch):
    class FakeReport:
        def __init__(self, parent):
            self.parent, self.text = parent, None

        def set_report(self, text):
            self.text = text

        def ShowModal(self):
            pass

        def Destroy(self):
            pass

    made = []
    monkeypatch.setattr(claude_updates, "ClaudeReportDialog",
                        lambda parent: made.append(FakeReport(parent))
                        or made[-1])
    monkeypatch.setattr(claude_updates, "run_off_ui", Inline())
    monkeypatch.setattr(updater, "installation_report",
                        lambda *args: "The report.")
    monkeypatch.setattr(claude_updates.wx, "CallAfter",
                        lambda fn, *args: fn(*args))
    updates.made.on_report()
    assert made[0].parent is updates.made.frame
    assert made[0].text == "The report."


def test_every_outcome_has_its_own_title():
    same = claude_updates._outcome_text(True, "", "2.1.300", "2.1.300", False)
    moved = claude_updates._outcome_text(True, "", "2.1.275", "2.1.300", True)
    failed = claude_updates._outcome_text(False, "", "2.1.275", None, False)
    assert same[:2] == (True, "Claude Code is up to date")
    assert moved[:2] == (True, "Claude Code updated") and "restored" in moved[2]
    assert failed[:2] == (False, "Claude Code update failed")


def test_an_offered_version_that_did_not_arrive_is_a_failure():
    """`claude update` says it succeeded when claude.exe could not be
    replaced."""
    printed = "Successfully updated from 2.1.330 to version 2.1.346"
    ok, title, message = claude_updates._outcome_text(
        True, printed, "2.1.330", "2.1.330", False, offered="2.1.346")
    assert not ok and title == "Claude Code update failed"
    assert "2.1.330 is still installed, not 2.1.346" in message
    assert "Successfully" not in message


def test_update_anyway_that_changes_nothing_is_up_to_date():
    ok, title, _ = claude_updates._outcome_text(
        True, "", "2.1.330", "2.1.330", False, offered=None)
    assert ok and title == "Claude Code is up to date"


def test_the_report_does_not_probe_again_what_the_check_found(monkeypatch):
    """winget's check alone can take a minute."""
    def must_not_run():
        raise AssertionError("probed again")

    monkeypatch.setattr(updater, "installed_version", must_not_run)
    monkeypatch.setattr(updater, "check_for_update", must_not_run)
    monkeypatch.setattr(updater, "doctor_summary", lambda: [])
    monkeypatch.setattr(updater, "path_matches", lambda: [])
    monkeypatch.setattr(updater, "detect_install_method",
                        lambda doctor=None: "winget")
    report = updater.installation_report(
        "2.1.275", updater.UpdateCheck(updater.AVAILABLE, "2.1.300"))
    assert "Version: 2.1.275" in report
    assert "an update to 2.1.300 is available" in report


def test_closing_the_window_stops_the_still_checking_line(updates):
    stopped = []
    updates.made._checking = True
    updates.made._reassurer = SimpleNamespace(Stop=lambda: stopped.append(1))
    updates.made.close()
    assert stopped == [1]
    assert updates.made._reassurer is None and not updates.made._checking


# ---- what a native install's check reads -----------------------------------

def doctor(auto, channel="latest"):
    return [f"Auto-updates: {auto}", f"Auto-update channel: {channel}"]


@pytest.mark.parametrize("line, on", [
    ("enabled", True),
    ("disabled (set by env: DISABLE_AUTOUPDATER)", False),
    ("disabled (config)", False),
    ("Managed by package manager", None),
])
def test_doctor_says_whether_claude_code_updates_itself(line, on):
    assert updater.auto_updates_on(doctor(line)) is on


@pytest.fixture
def native(monkeypatch):
    """The channels asked for, and what the server answers."""
    server = SimpleNamespace(asked=[], latest="2.1.341")

    def latest(channel):
        server.asked.append(channel)
        return server.latest

    monkeypatch.setattr(updater, "_native_latest", latest)
    monkeypatch.setattr(updater, "installed_version", lambda: "2.1.318")
    return server


def test_a_native_install_that_updates_itself_is_not_checked(native):
    check = updater._native_check(doctor("enabled"))
    assert check.status == updater.SELF_UPDATING and native.asked == []


def test_with_its_updates_off_a_native_install_is_checked(native):
    assert updater._native_check(doctor("disabled (config)")) == \
        updater.UpdateCheck(updater.AVAILABLE, "2.1.341")
    assert native.asked == ["latest"]


def test_the_check_follows_the_install_channel(native):
    updater._native_check(doctor("disabled (config)", "stable"))
    assert native.asked == ["stable"]


def test_a_server_that_does_not_answer_is_never_up_to_date(native):
    native.latest = None
    assert updater._native_check(doctor("disabled (config)")).status == \
        updater.UNKNOWN


def test_a_native_install_at_the_newest_is_up_to_date(native):
    native.latest = "2.1.318"
    assert updater._native_check(doctor("disabled (config)")).status == \
        updater.CURRENT


def test_a_check_does_not_probe_again_what_the_caller_read(native, monkeypatch):
    """`claude doctor` alone takes about a second."""
    def must_not_run():
        raise AssertionError("probed again")

    monkeypatch.setattr(updater, "installed_version", must_not_run)
    monkeypatch.setattr(updater, "doctor_summary", must_not_run)
    monkeypatch.setattr(updater, "detect_install_method",
                        lambda doctor=None: "native")
    check = updater.check_for_update(doctor("disabled (config)"), "2.1.318")
    assert check == updater.UpdateCheck(updater.AVAILABLE, "2.1.341")
