"""First-run setup runs in the Welcome window, before any project window
exists: each step owed in turn, then a summary, then the first project window
starts Claude once. Steps are driven on stand-ins: the real ones open
modals."""

from types import SimpleNamespace

import pytest
import wx

import settings
from helpers import Inline
from ui import main_frame, sign_in, sign_in_dialog, welcome_window
from ui.welcome_window import SetupRecord, WelcomeWindow


# ---- which window a launch opens ---------------------------------------------

@pytest.mark.parametrize("installed, offered, root, allowed, needed", [
    (False, True, "C:\\P", True, True),
    (True, False, "C:\\P", True, True),
    (True, True, None, True, True),
    (True, True, "C:\\P", False, True),
    (True, True, "C:\\P", True, False),
])
def test_setup_opens_while_claude_code_is_missing_or_a_step_is_owed(
        monkeypatch, saved_settings, installed, offered, root, allowed,
        needed):
    monkeypatch.setattr(sign_in.updater, "is_installed", lambda: installed)
    # As on a Mac, where setup offers the system's permissions too.
    monkeypatch.setattr(sign_in.permissions, "NEEDED", True)
    saved_settings[settings.SIGN_IN_OFFERED] = offered
    saved_settings[settings.PROJECTS_ROOT] = root
    saved_settings[settings.PERMISSIONS_OFFERED] = allowed
    assert sign_in.setup_needed() is needed


# ---- the order of the steps ----------------------------------------------------

@pytest.fixture
def steps(monkeypatch):
    """`WelcomeWindow._advance` on a stand-in, with every step recorded and
    each fresh event-loop turn run as soon as the last one returns."""
    later = []
    monkeypatch.setattr(welcome_window.wx, "CallAfter",
                        lambda work, *args: later.append(work))
    state = {"installed": False}
    monkeypatch.setattr(welcome_window.updater, "is_installed",
                        lambda: state["installed"])
    ran = []
    window = SimpleNamespace(
        _install_tried=False, _sign_in_tried=False, _features_owed=False,
        record=SetupRecord(), folder_chosen=True, state=state)
    window._advance = lambda: WelcomeWindow._advance(window)
    window._permissions_done = (
        lambda: WelcomeWindow._permissions_done(window))
    window._settle_interrupted = (
        lambda: WelcomeWindow._settle_interrupted(window))
    # As on a Mac, where macOS asks for permissions, with one step owed.
    monkeypatch.setattr(welcome_window.sign_in.permissions, "NEEDED", True)
    monkeypatch.setattr(welcome_window, "_permission_steps",
                        lambda: [SimpleNamespace(key="step")])

    class Permissions:
        def __init__(self, parent, steps, finished, answers, news=""):
            self.finished, self.answers = finished, answers

        def start(self):
            ran.append("permissions")
            self.answers.done.append("Allowed.")
            self.finished()

    monkeypatch.setattr(welcome_window, "PermissionSetup", Permissions)
    window._step = lambda name: None

    def install():
        ran.append("install")
        return False

    window._install = install
    window._probe_account = lambda: ran.append("sign in")

    def folder():
        ran.append("folder")
        if window.folder_chosen:
            settings.PROJECTS_ROOT.save(r"C:\Projects")
        return window.folder_chosen

    window._folder = folder
    window._features = lambda: ran.append("features")
    window._stopped = lambda text: ran.append(("stopped", text))
    window._summary = lambda: ran.append("summary")

    def run():
        window._advance()
        while later:
            later.pop(0)()
        return ran

    window.run = run
    return window


def test_the_install_comes_first_then_the_account_probe(steps,
                                                        saved_settings):
    def install():
        steps.state["installed"] = True
        steps.ran_install = True
        return True

    steps._install = install
    # The sign-in carries on from the probe's answer, which never comes here.
    assert steps.run() == ["sign in"]
    assert steps.ran_install


def test_a_failed_install_stops_setup_and_continue_tries_it_again(
        steps, saved_settings):
    """Every later step is for using Claude Code."""
    assert steps.run() == ["install",
                           ("stopped", welcome_window._INSTALL_FAILED)]
    assert steps.run()[2] == "install"


def test_an_install_waiting_on_a_restart_puts_off_sign_in_and_carries_on(
        steps, saved_settings):
    steps._install = lambda: True
    assert steps.run() == ["folder", "features", "permissions", "summary"]
    assert any("Signing in, which needs Claude Code" in line
               for line in steps.record.later)


@pytest.fixture
def install_window(monkeypatch):
    """`claude_install.install` with its window and worker run in line. The
    titles and status box texts it finished with are in `finished`."""
    from ui import claude_install

    monkeypatch.setattr(claude_install, "run_off_ui", Inline())
    finished = []

    class Dialog:
        def __init__(self, _parent, _title, _heading, _bar, start, **_kw):
            self.start = start

        def ShowModal(self):
            self.start(self)

        def Destroy(self):
            pass

        def finish(self, title, _heading, _button, complete, retry=False,
                   details=""):
            finished.append((title, details))

    monkeypatch.setattr(claude_install, "ProgressDialog", Dialog)
    return SimpleNamespace(module=claude_install, finished=finished)


def test_try_again_finds_a_copy_installed_by_hand(install_window,
                                                  monkeypatch):
    """The failure shows the command, so the user may have run it."""
    module = install_window.module
    monkeypatch.setattr(module, "_usable_version", lambda: "2.1.300")
    monkeypatch.setattr(module.updater, "install",
                        lambda: pytest.fail("the installer ran"))
    outcome = module.install(None, "Next.")
    assert outcome.installed and outcome.version == "2.1.300"
    assert [title for title, _ in install_window.finished] == [
        "Claude Code installed"]


def test_a_failed_install_shows_what_the_installer_said(install_window,
                                                         monkeypatch):
    module = install_window.module
    monkeypatch.setattr(module, "_usable_version", lambda: None)
    output = "\n".join(f"line {n}" for n in range(1, 10)) + "\n\n"
    monkeypatch.setattr(module.updater, "install", lambda: (False, output))
    outcome = module.install(None, "Next.")
    assert not (outcome.installed or outcome.restart)
    title, details = install_window.finished[0]
    assert title == "Install failed"
    assert details == "The error was: " + "\n".join(
        f"line {n}" for n in range(4, 10))


@pytest.mark.usefixtures("app", "no_focus")
def test_saying_the_heading_leaves_the_details_in_the_status_box():
    from ui import claude_install
    from ui.progress_dialog import ProgressDialog

    dialog = ProgressDialog(None, "Installing", "Installing.", "Progress:",
                            lambda _dialog: None, still="installing")
    try:
        details = claude_install.failure_details(
            "The remote name could not be resolved: 'claude.ai'")
        dialog.finish("Install failed", "It failed.", "&Close",
                      complete=False, retry=True, details=details)
        dialog.steps.close()
        dialog.say("It failed.")
        # All of it, though the box shows two lines.
        assert dialog.status.GetValue() == details
    finally:
        dialog.Destroy()


def test_a_silent_failure_says_there_was_no_error_message():
    from ui import claude_install

    assert claude_install.failure_details("").startswith(
        "The installer gave no error message.")


def test_leaving_the_folder_step_stops_setup_before_the_features(
        steps, saved_settings):
    steps.state["installed"] = True
    saved_settings[settings.SIGN_IN_OFFERED] = True
    steps.folder_chosen = False
    assert steps.run() == ["folder", ("stopped", welcome_window._NO_FOLDER)]


def test_a_returning_setup_resumes_at_the_first_step_not_done(
        steps, saved_settings):
    steps.state["installed"] = True
    saved_settings[settings.SIGN_IN_OFFERED] = True
    saved_settings[settings.PROJECTS_ROOT] = "C:\\Projects"
    # Left during the permissions step: it is where setup carries on.
    assert steps.run() == ["permissions", "summary"]
    assert saved_settings[settings.PERMISSIONS_OFFERED] is True
    assert steps.run()[2:] == ["summary"]


# ---- what the steps leave in the summary --------------------------------------

def test_the_summary_says_what_was_done_and_what_was_put_off():
    record = SetupRecord()
    record.done.append(r"Your project folder is C:\P.")
    record.later.append("Signing in.")
    text = record.summary()
    assert text.startswith("Setup is done. Press Start Claudio")
    assert r"Done: Your project folder is C:\P." in text
    assert "Still to do: Signing in." in text


def test_a_restart_says_to_reopen_claudio():
    record = SetupRecord()
    record.restart = True
    assert "has to be reopened" in record.summary()


@pytest.mark.parametrize("outcome, logged_in, done, later", [
    (sign_in_dialog.SIGNED_IN, False, "signed in as a@b.c", None),
    (sign_in_dialog.CANCELLED, True, "You kept old@b.c", None),
    (sign_in_dialog.CANCELLED, False, None, "Log in or change account"),
    (sign_in_dialog.FAILED, False, None, "did not finish"),
    (sign_in_dialog.TERMINAL, False, None, "A terminal has opened"),
])
def test_each_sign_in_outcome_is_recorded(outcome, logged_in, done, later):
    window = SimpleNamespace(record=SetupRecord())
    WelcomeWindow._record_sign_in(window, outcome, {"email": "a@b.c"},
                                  "A terminal has opened.", logged_in,
                                  "old@b.c")
    if done:
        assert any(done in line for line in window.record.done)
    if later:
        assert any(later in line for line in window.record.later)


_FREE = {"loggedIn": True, "email": "a@b.c", "subscriptionType": "free"}


@pytest.mark.parametrize("outcome, account, free", [
    # A free login kept, which Claude Code says is signed in.
    (sign_in_dialog.CANCELLED, None, True),
    # Signing in afresh with a free account.
    (sign_in_dialog.SIGNED_IN, _FREE, False),
])
def test_a_free_plan_is_left_for_later_not_kept(outcome, account, free):
    window = SimpleNamespace(record=SetupRecord())
    WelcomeWindow._record_sign_in(window, outcome, account, "", True,
                                  "a@b.c", free)
    assert not any("You kept" in line for line in window.record.done)
    assert any("free plan" in line for line in window.record.later)


@pytest.mark.parametrize("status, free, plan", [
    (_FREE, True, "Free"),
    ({"loggedIn": True, "subscriptionType": "team"}, False, "Team"),
    ({"loggedIn": False, "subscriptionType": "free"}, False, "Free"),
    ({"loggedIn": True}, False, ""),
    ({"error": "no answer"}, False, ""),
    (None, False, ""),
])
def test_the_plan_is_read_from_the_account(status, free, plan):
    from ui import account_info_dialog
    from updater import on_free_plan

    assert on_free_plan(status) is free
    assert account_info_dialog.plan_label(status) == plan


def test_the_sign_in_window_opens_with_the_account_and_its_plan():
    """The same words in setup and in Log in or change account."""
    free = sign_in.account_opening(_FREE)
    assert "free Claude plan" in free.intro
    assert free.way_out == "&Later" and not free.keeping
    team = sign_in.account_opening(
        {"loggedIn": True, "email": "a@b.c", "subscriptionType": "team"})
    assert "signed in as a@b.c, on the Team plan" in team.intro
    assert team.way_out == "&Keep this account" and team.keeping
    assert sign_in.account_opening({"loggedIn": False}) is None
    assert sign_in.account_opening(None) is None


def test_the_assistant_line_says_how_to_reach_it(monkeypatch):
    """The summary's instruction for the Voice Assistant has to be one the
    listener acts on: it takes only a greeting before the name."""
    from voice import commands

    class Features:
        launcher_on, assistant_on, voice_input_on = False, True, False
        assistant_voice = "chosen"

        def __init__(self, *_args):
            pass

        def ShowModal(self):
            return wx.ID_OK

        def Destroy(self):
            pass

    monkeypatch.setattr(welcome_window, "OptionalFeaturesDialog", Features)
    applied = []
    monkeypatch.setattr(
        welcome_window.feature_switches, "apply",
        lambda *args, **kwargs: (applied.append(kwargs["voice"])
                                 or SimpleNamespace(outcome=None)))
    monkeypatch.setattr(welcome_window.updater, "is_installed", lambda: True)
    window = SimpleNamespace(record=SetupRecord(),
                             _background_report=lambda *args: None)
    WelcomeWindow._features(window)
    assert applied == ["chosen"]
    line = next(line for line in window.record.done
                if "Voice Assistant from anywhere" in line)
    example = line.split("as in ", 1)[1].rstrip(".")
    assert commands.claudio_request(example) is not None


# ---- leaving -----------------------------------------------------------------

def _close_event(can_veto=True):
    vetoed = []
    return SimpleNamespace(CanVeto=lambda: can_veto,
                           Veto=lambda: vetoed.append(True), vetoed=vetoed)


def test_leaving_asks_and_can_be_refused():
    destroyed = []
    window = SimpleNamespace(_leave=lambda: False,
                             Destroy=lambda: destroyed.append(True))
    event = _close_event()
    WelcomeWindow._on_close(window, event)
    assert event.vetoed == [True]
    assert destroyed == []


@pytest.fixture
def summary(monkeypatch):
    """`WelcomeWindow._summary` on a stand-in, with the summary dialog
    answering `summary.answer`."""
    opened, destroyed = [], []

    class Dialog:
        def __init__(self, _parent, _record, before_start=None):
            self.before_start = before_start

        def ShowModal(self):
            # Start Claudio runs what comes before the start, as the real
            # button does, and the dialog ends once it is done.
            if summary.answer == wx.ID_OK and self.before_start:
                ended = []
                self.before_start(lambda: ended.append(True))
                assert ended
            return summary.answer

        def Destroy(self):
            pass

    monkeypatch.setattr(welcome_window, "SummaryDialog", Dialog)
    window = SimpleNamespace(record=SetupRecord(), SetTitle=lambda t: None,
                             _on_start=lambda reopen, done: opened.append(True),
                             Destroy=lambda: destroyed.append(True),
                             _focus_log=SimpleNamespace(close=lambda: None))

    def summary():
        WelcomeWindow._summary(window)
        return opened, destroyed

    summary.window = window
    return summary


@pytest.mark.parametrize("answer, restart, opens", [
    (wx.ID_OK, False, True),
    (wx.ID_CANCEL, False, False),
    (wx.ID_OK, True, False),
])
def test_the_summary_opens_the_project_window_only_on_start_claudio(
        summary, answer, restart, opens):
    """Escape, or an install that needs Claudio reopened, closes setup
    without opening one: setup is done either way."""
    summary.answer = answer
    summary.window.record.restart = restart
    opened, destroyed = summary()
    assert opened == ([True] if opens else [])
    assert destroyed == [True]


# ---- the project window ------------------------------------------------------

def _frame(background=False):
    calls = []
    frame = SimpleNamespace(
        engine=None, background=background, resumed_at_launch=None,
        calls=calls,
        notify=lambda text, title=None: calls.append(f"notify {text}"),
        updates=SimpleNamespace(
            maybe_auto_check=lambda: calls.append("check")),
        app_updates=SimpleNamespace(start=lambda: None,
                                    launch_report=lambda: ""),
        transcript=SimpleNamespace(focus_input=lambda: None))
    return frame


def test_a_window_without_claude_code_says_so_and_never_asks(monkeypatch):
    """Setup has just said why the install did not happen."""
    monkeypatch.setattr(main_frame.updater, "is_installed", lambda: False)
    opened = []
    monkeypatch.setattr(wx.Dialog, "ShowModal",
                        lambda self: opened.append(self) or wx.ID_CANCEL)
    monkeypatch.setattr(wx, "MessageBox",
                        lambda *args: opened.append(args) or wx.NO)
    frame = _frame()
    main_frame.MainFrame._startup_focus(frame)
    assert opened == []
    assert any(main_frame.NOT_INSTALLED in call for call in frame.calls)


def test_a_background_window_without_claude_code_says_nothing(monkeypatch):
    """Its windows are hidden."""
    monkeypatch.setattr(main_frame.updater, "is_installed", lambda: False)
    frame = _frame(background=True)
    main_frame.MainFrame._startup_focus(frame)
    assert frame.calls == []


# ---- the real window -------------------------------------------------------

def _texts(window):
    return [child.GetLabel() for child in window.GetChildren()
            if isinstance(child, wx.StaticText) and child.IsShown()]


@pytest.mark.usefixtures("app", "no_focus")
def test_the_welcome_is_paragraphs_with_nothing_said_twice(monkeypatch):
    """Static text is read in full as the dialog opens. The speech sink is a
    static named after the window, so made up front it is read too."""
    monkeypatch.setattr(welcome_window.updater, "is_installed", lambda: True)
    window = WelcomeWindow(lambda: None)
    try:
        assert window.GetEscapeId() == wx.ID_NONE
        assert window.button.GetLabel() == "&Get started"
        # Two tab stops: with one, Tab is silent.
        assert [b.GetLabel() for b in window.GetChildren()
                if isinstance(b, wx.Button)] == ["&Get started",
                                                 "&Leave setup"]
        texts = _texts(window)
        assert any("Signing in" in text for text in texts)
        assert not any("Installing Claude Code" in text for text in texts)
        assert not any(welcome_window.TITLE in text for text in texts)
        assert window._notifier._sink is None
    finally:
        window.Destroy()


# ---- a window behind one of its own dialogs ---------------------------------

def test_focus_waits_while_a_dialog_of_the_window_is_open(monkeypatch):
    """Focus put in the window behind takes the keyboard from the dialog,
    which is left open and unannounced."""
    from ui import native_transcript

    monkeypatch.setattr(native_transcript.chrome, "behind_a_modal",
                        lambda window: True)
    focused = []
    top = SimpleNamespace(IsShown=lambda: True)
    transcript = SimpleNamespace(
        widget=SimpleNamespace(GetTopLevelParent=lambda: top), _wanted=None)
    ctrl = SimpleNamespace(SetFocus=lambda: focused.append(True))
    assert native_transcript.NativeTranscript._focus(transcript, ctrl) is False
    assert focused == []
    assert transcript._wanted is ctrl


@pytest.mark.parametrize("on_activate", [
    main_frame.MainFrame._on_activate_app, WelcomeWindow._on_activate])
def test_activation_behind_a_dialog_is_passed_on_to_it(monkeypatch,
                                                       on_activate):
    later = []
    for module in (main_frame, welcome_window):
        monkeypatch.setattr(module.chrome, "behind_a_modal",
                            lambda window: True)
        monkeypatch.setattr(module.wx, "CallAfter",
                            lambda work, *args: later.append((work, args)))
    window = SimpleNamespace(_activated_once=False,
                             _focus_log=SimpleNamespace(watch=lambda: None))
    event = SimpleNamespace(GetActive=lambda: True, Skip=lambda: None)
    on_activate(window, event)
    assert later == [(main_frame.chrome.forward_to_modal, (window,))]


@pytest.mark.usefixtures("app", "no_focus")
def test_setup_stopped_short_says_so_and_offers_to_carry_on(monkeypatch):
    monkeypatch.setattr(welcome_window.updater, "is_installed", lambda: True)
    window = WelcomeWindow(lambda: None)
    said = []
    window.say = said.append
    try:
        window._stopped(welcome_window._INSTALL_FAILED)
        assert window.button.GetLabel() == "&Continue setup"
        assert window.status.IsShown()
        assert said == [welcome_window._INSTALL_FAILED]
    finally:
        window.Destroy()


@pytest.mark.usefixtures("app", "no_focus")
def test_the_summary_is_paragraphs_with_start_claudio_first():
    from ui.welcome_window import SummaryDialog

    record = SetupRecord()
    record.done.append("You are signed in as a@b.c.")
    dialog = SummaryDialog(None, record)
    try:
        assert dialog.start.GetLabel() == "&Start Claudio"
        buttons = [c for c in dialog.GetChildren()
                   if isinstance(c, wx.Button)]
        assert buttons[0] is dialog.start
        assert [b.GetLabel() for b in buttons][1:] == ["C&lose"]
        assert dialog._notifier._sink is None
    finally:
        dialog.Destroy()


@pytest.mark.usefixtures("app", "no_focus")
@pytest.mark.parametrize("restart, pressed", [(False, wx.ID_CANCEL),
                                              (True, wx.ID_OK)])
def test_escape_leaves_the_summary_whichever_buttons_it_has(restart, pressed):
    from ui.welcome_window import SummaryDialog

    record = SetupRecord()
    record.restart = restart
    dialog = SummaryDialog(None, record)
    presses = []
    dialog.Bind(wx.EVT_BUTTON, lambda event: presses.append(event.GetId()))
    try:
        escape = wx.KeyEvent(wx.wxEVT_CHAR_HOOK)
        escape.SetKeyCode(wx.WXK_ESCAPE)
        dialog.ProcessEvent(escape)
        assert presses == [pressed]
    finally:
        dialog.Destroy()


# ---- carrying on after a reopen ----------------------------------------------

def test_what_setup_did_is_kept_across_a_reopen(saved_settings):
    record = SetupRecord()
    record.done.append("Claudio can use the microphone.")
    record.answered.append("microphone")
    record.asking = "screen_recording"
    record.save()
    again = SetupRecord(settings.SETUP_PROGRESS.get())
    assert again.done == ["Claudio can use the microphone."]
    assert again.answered == ["microphone"]
    assert again.asking == "screen_recording"


@pytest.mark.parametrize("given", [True, False])
def test_the_step_claudio_was_quit_during_is_settled(monkeypatch,
                                                     saved_settings, given):
    """Given: done, with its sentence for a reopened Claudio, and said.
    Not given: asked again, and said."""
    from permission_step import Step

    offered = []
    screen = Step(key="screen_recording", title="Screen Recording", why="",
                  how="", done="Once reopened.", later="Later.",
                  granted=lambda: given, ask=lambda: None, restart=True,
                  reopened="Self Drive can look at windows.",
                  offered=lambda: offered.append(True))
    monkeypatch.setattr(welcome_window.permissions, "every_step",
                        lambda: [screen])
    window = SimpleNamespace(record=SetupRecord({"asking": "screen_recording"}))
    WelcomeWindow._settle_interrupted(window)
    record = window.record
    assert record.asking is None
    if given:
        assert record.done == ["Self Drive can look at windows."]
        assert record.answered == ["screen_recording"] and offered
        assert record.news == ("Claudio has been reopened, and Screen "
                               "Recording is on.")
    else:
        assert record.done == [] and record.answered == []
        assert "asked for again" in record.news
    assert settings.SETUP_PROGRESS.get()["asking"] is None


def test_the_summary_reopens_claudio_when_a_permission_needs_it(summary):
    """In a new process, which the summary waits to hand the front to: with
    no window, this one gives up the front and the new window opens
    behind."""
    starts = []

    def start(reopen, done):
        starts.append(reopen)
        done()

    summary.window._on_start = start
    summary.answer = wx.ID_OK
    summary.window.record.reopen = True
    summary()
    assert starts == [True]
    assert "Claudio reopens" in summary.window.record.summary()
