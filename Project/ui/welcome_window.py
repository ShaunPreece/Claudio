"""First-run setup: the "Welcome to Claudio" window, which a launch opens instead
of a project window while Claude Code is missing or a setup step is owed
(`sign_in.setup_needed`).

It says what is about to happen, and Get started runs each step still owed as
a modal of its own: installing Claude Code, signing in, the project folder,
then the optional features and their download. The summary of what was done
and what was put off opens last, and its Start Claudio opens the first project
window.

THIS WINDOW STAYS UP BEHIND EVERY STEP. With no Claudio window in front
between two dialogs, Windows gives the foreground to another app and the next
dialog opens behind it, unannounced; and sign-in brings this window back
after the browser.

TEXT IS STATIC PARAGRAPHS, AND WHAT CHANGES OPENS A DIALOG. A dialog's static
text is read in full as it opens; a read-only text box is read as its label
and first line. JAWS reads a dialog's text only as it opens, so the summary is
a dialog of its own rather than this window's text replaced, and each step is
a modal rather than a page.

STRAIGHT ON THE DIALOG, NO PANEL, so JAWS reads the paragraphs as it opens
(`ui.paragraphs.add_paragraphs`). The panel `ThemedDialog` asks for is there
for a checkbox, and these windows hold none.

Leaving before the summary asks, then exits: the next launch shows this
window again and carries on at the first step not done.
"""

import os

import wx

import background
import features
import folder_links
import permissions
import settings
import system_quit
import updater
from applog import log
from focus_log import FocusLog
from ui import (
    account_info_dialog,
    announce,
    claude_install,
    feature_switches,
    sign_in,
    sign_in_dialog,
)
from ui import window_chrome as chrome
from ui.dark_mode import ThemedDialog
from ui.onboarding_dialog import (
    CHOICE_BROWSE,
    CHOICE_HOME,
    OptionalFeaturesDialog,
    ProjectFolderDialog,
)
from ui.paragraphs import add_paragraphs, set_wrapped
from ui.permission_setup import (
    Answers,
    PermissionSetup,
    close_settings_if_opened,
)
from ui.voice_setup import NOT_READY
from ui.worker import run_off_ui
from voice import keys as voice_keys


TITLE = "Welcome to Claudio"

_LOGIN_ITEM = "Log in or change account, on the Claude menu"
_SETTINGS_ITEM = "App settings, on the Tools menu"
_FREE_PLAN_LINE = (
    "Your Claude account is on the free plan, which Claude Code cannot use. "
    f"Once it is upgraded, or to use another account, choose {_LOGIN_ITEM}.")

_WRAP_DIP = 520

_LEAVE = ("To leave setup until the next time you open Claudio, press Leave "
          "setup or Escape.")
_INSTALL_FAILED = ("Setup is not finished: Claudio needs Claude Code, which "
                   "could not be installed. Press Continue setup to try again. "
                   + _LEAVE)
_NO_FOLDER = ("Setup is not finished: Claudio needs a folder for your "
              "projects. Press Continue setup to choose one. " + _LEAVE)


def intro_text(install, sign_in_owed, folder_owed, returning,
               permissions_owed=False):
    """What Get started is about to do, for the steps still owed."""
    steps = []
    if install:
        steps.append("Installing Claude Code, which Claudio runs on. It "
                     "downloads from Anthropic and can take a few minutes.")
    if sign_in_owed:
        steps.append("Signing in to your Claude account, in your web "
                     "browser.")
    if folder_owed:
        steps.append("Choosing the folder where your projects are kept.")
        steps.append("Choosing optional features, such as speaking to "
                     "Claudio instead of typing, and downloading what they "
                     "need.")
    if permissions_owed:
        steps.append("Allowing what Claudio's features need from macOS, "
                     "such as the microphone, each explained before macOS "
                     "asks.")
    # Numbered, so each is heard as a step of its own rather than run into
    # the next.
    return "\n\n".join([
        "Claudio still has some setup to finish."
        if returning else
        "Before your first conversation, Claudio needs a few things set up.",
        "When you press Get started, each of these opens in a window of its "
        "own:",
        *(f"{number}. {step}" for number, step in enumerate(steps, 1)),
        "To leave setup, press Leave setup or Escape. It carries on from "
        "where it stopped the next time you open Claudio.",
    ])


class SetupRecord(Answers):
    """What the steps did, for the summary, saved as it changes
    (`settings.SETUP_PROGRESS`), so setup carries on after a reopen. `saved`
    is what an earlier run of setup left."""

    def __init__(self, saved=None):
        super().__init__()
        saved = saved or {}
        self.done = list(saved.get("done", []))
        self.later = list(saved.get("later", []))
        self.problems = list(saved.get("problems", []))
        self.answered = list(saved.get("answered", []))
        self.asking = saved.get("asking")
        self.settings_was_open = saved.get("settings_was_open")
        # Installed, but not usable until Claudio is reopened.
        self.restart = False
        # Said first by whatever opens next, after a reopen part-way through
        # a step: what became of that step. Not saved.
        self.news = ""

    def save(self):
        settings.SETUP_PROGRESS.save({
            "done": self.done, "later": self.later,
            "problems": self.problems, "answered": self.answered,
            "asking": self.asking,
            "settings_was_open": self.settings_was_open})

    @staticmethod
    def clear():
        settings.SETUP_PROGRESS.save({})

    def summary(self):
        if self.restart:
            head = ("Claude Code is installed, but Claudio has to be reopened "
                    "before it can use it. Press Close, then open Claudio "
                    "again, and setup carries on from there.")
        elif self.reopen:
            head = ("Setup is done. Press Start Claudio, and Claudio reopens "
                    "so that everything you allowed works, then opens your "
                    "first conversation.")
        else:
            head = ("Setup is done. Press Start Claudio to open your first "
                    "conversation.")
        parts = [self.news, head] if self.news else [head]
        if self.done:
            parts.append("Done: " + " ".join(self.done))
        if self.later or self.problems:
            parts.append("Still to do: "
                         + " ".join(self.later + self.problems))
        return "\n\n".join(parts)


class SummaryDialog(ThemedDialog):
    """The end of setup, read in full as it opens. Ends wx.ID_OK for Start
    Claudio (Close after an install that needs a restart), wx.ID_CANCEL for
    Escape or the title bar."""

    def __init__(self, parent, record, before_start=None):
        """`before_start(done)`, when given, runs on Start Claudio, and the
        dialog stays up until it calls `done()`."""
        super().__init__(parent, title="Setup summary")
        self._before_start = before_start
        self._starting = False
        # Every control straight on the dialog: see the top of this file.
        sizer = wx.BoxSizer(wx.VERTICAL)
        add_paragraphs(self, sizer, record.summary(), wrap_dip=_WRAP_DIP,
                       border=12)
        row = wx.BoxSizer(wx.HORIZONTAL)
        row.AddStretchSpacer()
        # Created first, so it is where focus lands as the dialog opens.
        self.start = wx.Button(
            self, wx.ID_OK, "&Close" if record.restart else "&Start Claudio")
        self.start.SetDefault()
        row.Add(self.start, 0, wx.ALL, 5)
        if before_start is not None:
            self.start.Bind(wx.EVT_BUTTON, self._start)
        # A second button even when nothing else is offered: with one, Tab
        # lands where it already is and the reader says nothing at all.
        if not record.restart:
            row.Add(wx.Button(self, wx.ID_CANCEL, "C&lose"), 0, wx.ALL, 5)
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 7)
        self._notifier = announce.late_sink(self, sizer, "Setup summary")
        self.SetSizer(sizer)
        sizer.SetSizeHints(self)
        self.CentreOnParent()
        self.SetEscapeId(wx.ID_CANCEL)

    def _start(self, _event):
        if not self._starting:
            self._starting = True
            self._before_start(lambda: self and self.EndModal(wx.ID_OK))


class WelcomeWindow(ThemedDialog):
    """A top-level dialog, shown modeless, so it is the app's window in the
    taskbar and in Alt+Tab. `on_start(reopen, done)` opens the first project
    window, in a new process when `reopen`, as a permission given during
    setup takes effect only there; it then calls `done()` once that process
    may take the front. The summary stays up until then: with no window,
    this process gives up the front, and the new window opens behind."""

    def __init__(self, on_start):
        super().__init__(None, title=TITLE)
        self._on_start = on_start
        self._running = False
        self._summary_open = False
        self.record = SetupRecord(settings.SETUP_PROGRESS.get())
        self._install_tried = False
        self._sign_in_tried = False
        self._features_owed = False
        saved = settings.read_all()
        returning = bool(settings.SIGN_IN_OFFERED.get(saved)
                         or settings.PROJECTS_ROOT.get(saved))

        # Every control straight on the dialog: see the top of this file.
        sizer = wx.BoxSizer(wx.VERTICAL)
        # Shown only when setup stops short (`_stopped`).
        self.status = wx.StaticText(self, label="")
        self.status.Hide()
        sizer.Add(self.status, 0, wx.LEFT | wx.RIGHT | wx.TOP, 12)
        add_paragraphs(self, sizer, intro_text(
            not updater.is_installed(),
            not settings.SIGN_IN_OFFERED.get(saved),
            not settings.PROJECTS_ROOT.get(saved), returning,
            sign_in.permissions_owed(saved)),
            wrap_dip=_WRAP_DIP, border=12)
        row = wx.BoxSizer(wx.HORIZONTAL)
        row.AddStretchSpacer()
        # Its own id: wx.ID_OK in a modeless dialog hides the dialog.
        self.button = wx.Button(self, wx.ID_ANY, "&Get started")
        self.button.SetDefault()
        row.Add(self.button, 0, wx.ALL, 5)
        # As Escape does. Also the second tab stop: with one, Tab lands where
        # it already is and the reader says nothing at all.
        leave = wx.Button(self, wx.ID_ANY, "&Leave setup")
        leave.Bind(wx.EVT_BUTTON, lambda _event: self.Close())
        row.Add(leave, 0, wx.ALL, 5)
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 7)
        self._notifier = announce.late_sink(self, sizer, TITLE)
        self.SetSizer(sizer)
        sizer.SetSizeHints(self)
        self.CentreOnScreen()
        # As a project window has, when it is on: setup is where what a
        # screen reader is told matters most.
        self._focus_log = FocusLog()
        self._focus_log.attach(self.GetHandle())

        # Escape leaves setup, as the title bar's close does.
        self.SetEscapeId(wx.ID_NONE)
        self.Bind(wx.EVT_CHAR_HOOK, self._on_key)
        self.button.Bind(wx.EVT_BUTTON, self._on_button)
        self.Bind(wx.EVT_CLOSE, self._on_close)
        self.Bind(wx.EVT_ACTIVATE, self._on_activate)
        if self.record.asking is not None:
            # Quit part-way through a step, as macOS does to apply Screen
            # Recording: carries on by itself.
            self.Bind(wx.EVT_SHOW, self._carry_on)
        # A quit from the system, such as macOS's Quit and Reopen, goes ahead
        # without "Leave setup?". What setup has done is saved as it goes.
        system_quit.watch(self._on_system_quit)
        self.Bind(wx.EVT_WINDOW_DESTROY, self._on_destroy)

    def say(self, sentence):
        if self:
            self._notifier.say(sentence, announce.ALL, "setup")

    # ---- the steps -----------------------------------------------------------

    def _advance(self):
        """Run the first step still owed, or show the summary. Each step
        opens on a fresh event-loop turn: opened inline, the keypress that
        closed the last dialog can still be queued and press a button in the
        next one."""
        if not self:
            return
        self.record.save()
        if not self._install_tried and not updater.is_installed():
            self._install_tried = True
            self._step("Installing Claude Code")
            if not self._install():
                # Every later step is for using Claude Code, so setup waits
                # here, and Continue setup tries the install again.
                self._install_tried = False
                self._stopped(_INSTALL_FAILED)
                return
        elif not self._sign_in_tried and not settings.SIGN_IN_OFFERED.get():
            self._sign_in_tried = True
            if updater.is_installed():
                self._step("Signing in")
                self._probe_account()
                return
            self.record.later.append(
                "Signing in, which needs Claude Code. Setup offers it the "
                "next time you open Claudio.")
        elif not settings.PROJECTS_ROOT.get():
            self._step("Choosing your project folder")
            if not self._folder():
                self._stopped(_NO_FOLDER)
                return
            self._features_owed = True
        elif self._features_owed:
            self._features_owed = False
            self._step("Optional features")
            self._features()
        elif sign_in.permissions_owed():
            self._settle_interrupted()
            steps = [step for step in _permission_steps()
                     if step.key not in self.record.answered]
            if steps:
                self._step("Permissions")
                # Runs over several turns of the event loop, around the
                # system's own prompts, and comes back to `_advance`.
                PermissionSetup(self, steps, self._permissions_done,
                                answers=self.record,
                                news=self.record.news).start()
                self.record.news = ""
                return
            # Reopened after the last step, whose System Settings is open.
            close_settings_if_opened(self.record)
            settings.PERMISSIONS_OFFERED.save(True)
        else:
            self._summary()
            return
        wx.CallAfter(self._advance)

    def _step(self, name):
        """The title names the step: Alt+Tab lists this window and lands on
        the step's dialog, so the entry says where it goes."""
        log(f"setup: step: {name}", name="setup")
        self.SetTitle(f"{TITLE}. {name}")

    def _install(self):
        """False if Claude Code is neither installed nor waiting on a
        restart of Claudio."""
        outcome = claude_install.install(
            self, "Press Continue to carry on with setup.")
        if outcome.installed:
            version = f" {outcome.version}" if outcome.version else ""
            self.record.done.append(f"Claude Code{version} is installed.")
        elif outcome.restart:
            self.record.restart = True
        return outcome.installed or outcome.restart

    def _probe_account(self):
        # A probe that fails is treated as signed out, so the sign-in step is
        # offered rather than setup stopping.
        run_off_ui(updater.auth_status, self._sign_in, lambda _exc: self._sign_in(None),
                   owner=self, name="setup-auth")

    def _sign_in(self, status):
        """`status` is `claude auth status` data, or None."""
        logged_in = isinstance(status, dict) and status.get("loggedIn") is True
        email = status.get("email") if isinstance(status, dict) else None
        free = updater.on_free_plan(status)
        # The sign-in dialog is the question: it explains, and nothing starts
        # until Continue, so a message box asking first would ask twice.
        if free:
            # Not offered as an account to keep: a free login is signed in as
            # far as Claude Code says, and fails only once it is used.
            who = f" as {email}" if email else ""
            intro = (f"You are signed in{who}. {sign_in_dialog.FREE_PLAN_WORDS} "
                     "To sign in with a different account now, press "
                     "Continue. Otherwise press Later.")
            cancel_label = "&Later"
        elif logged_in:
            who = f" as {email}" if email else ""
            plan = account_info_dialog.plan_label(status)
            on = f", on the {plan} plan" if plan else ""
            intro = (f"You are signed in{who}{on}. To switch to a different "
                     "Claude account, press Continue. Otherwise press Keep "
                     "this account.")
            cancel_label = "&Keep this account"
        else:
            intro = ("You are not signed in to a Claude account yet. Press "
                     "Continue to sign in now, or Later to do it from the "
                     "Claude menu another time.")
            cancel_label = "&Later"
        after = ("Next, choose where your projects are kept."
                 if not settings.PROJECTS_ROOT.get() else "")
        outcome, account, said = sign_in.sign_in(
            self, after, intro, cancel_label, cwd=os.path.expanduser("~"))
        settings.SIGN_IN_OFFERED.save(True)
        self._record_sign_in(outcome, account, said, logged_in, email, free)
        wx.CallAfter(self._advance)

    def _record_sign_in(self, outcome, account, said, logged_in, email,
                        free=False):
        """`free`: the login found before signing in is on the free plan."""
        record = self.record
        if outcome == sign_in_dialog.SIGNED_IN:
            who = (account or {}).get("email") or "your Claude account"
            record.done.append(f"You are signed in as {who}.")
            if updater.on_free_plan(account):
                record.later.append(_FREE_PLAN_LINE)
        elif free and outcome == sign_in_dialog.CANCELLED:
            record.later.append(_FREE_PLAN_LINE)
        elif outcome == sign_in_dialog.TERMINAL:
            record.later.append(said)
        elif outcome == sign_in_dialog.FAILED:
            record.later.append("Signing in did not finish. To try again, "
                                f"choose {_LOGIN_ITEM}.")
        elif logged_in:
            who = email or "the account you were signed in with"
            record.done.append(f"You kept {who}.")
        else:
            record.later.append(f"Signing in. When you are ready, choose "
                                f"{_LOGIN_ITEM}.")

    def _folder(self):
        """The projects folder, saved with the shortcut and pin asked for.
        False if the dialog was closed without a choice. A cancelled folder
        browser returns to the choice."""
        while True:
            dlg = ProjectFolderDialog(self)
            try:
                dlg.ShowModal()
                choice = dlg.get_choice()
                folder = dlg.home_folder
                shortcut, pin = dlg.shortcut, dlg.pin
            finally:
                dlg.Destroy()
            if choice == CHOICE_HOME:
                try:
                    os.makedirs(folder, exist_ok=True)
                except OSError as exc:
                    wx.MessageBox(f"Could not create the folder {folder}: "
                                  f"{exc}", "Project folder",
                                  wx.OK | wx.ICON_ERROR, self)
                    continue
            elif choice == CHOICE_BROWSE:
                folder = self._browse()
                if not folder:
                    continue
            else:
                return False
            break
        folder_links.set_root(folder, self._links_failed)
        folder_links.add_in_background(folder, shortcut, pin,
                                       self._links_failed)
        self.record.done.append(f"Your project folder is {folder}.")
        if shortcut:
            self.record.done.append(
                f"A {folder_links.SHORTCUT_NAME} to it is on the desktop.")
        if pin:
            self.record.done.append(f"It is {folder_links.PIN_NAME}.")
        return True

    def _browse(self):
        # DD_DIR_MUST_EXIST is left out because it hides "Make New Folder",
        # which lets this one dialog both pick and create.
        dlg = wx.DirDialog(self, "Choose or create your Claude project folder",
                           defaultPath=os.path.expanduser("~"),
                           style=wx.DD_DEFAULT_STYLE)
        try:
            return dlg.GetPath() if dlg.ShowModal() == wx.ID_OK else None
        finally:
            dlg.Destroy()

    def _links_failed(self, problems):
        """`folder_links` reporting from its worker thread."""
        wx.CallAfter(self._add_problem, " ".join(problems))

    def _background_report(self, problem, _note):
        # The summary says what is on; only a failure adds to it.
        if problem:
            self._add_problem(problem)

    def _add_problem(self, problem):
        if not self:
            return
        if self._summary_open:
            # Too late for a summary already being read.
            log(f"setup: after the summary: {problem}", name="setup")
            return
        self.record.problems.append(problem)

    def _features(self):
        saved = settings.read_all()
        model = settings.VOICE_MODEL.get(saved)
        key = voice_keys.saved(all_saved=saved)
        dlg = OptionalFeaturesDialog(
            self, settings.VOICE_INPUT.get(saved), settings.ASSISTANT.get(saved),
            settings.PROJECT_LAUNCHER.get(saved),
            background.voice_input_download_mb(model),
            background.assistant_download_mb(model),
            key.press())
        try:
            chosen = dlg.ShowModal() == wx.ID_OK
            launcher, assistant, voice_input = (dlg.launcher_on,
                                                dlg.assistant_on,
                                                dlg.voice_input_on)
        finally:
            dlg.Destroy()
        record = self.record
        if not chosen:
            record.done.append(
                "Optional features were left as they were. You can change "
                f"them in {_SETTINGS_ITEM}.")
            return
        # The features dialog has said what the voice key does, so the first
        # welcome need not (`MainFrame._voice_input_notice`).
        settings.VOICE_INPUT_TOLD.save(True)
        voice = feature_switches.apply(
            self, launcher, assistant, voice_input, first_run=True,
            report=self._background_report,
            # The background is never started before Claude Code is
            # installed: it would believe Claude Code missing for good. Nor
            # before the permissions step: started now, it uses what the
            # permissions guard, so macOS's prompts come up unexplained and
            # the Assistant speaks over setup. The first window starts it.
            start=updater.is_installed() and not sign_in.permissions_owed())
        record.done.append(
            "Optional features, which you can change in "
            f"{_SETTINGS_ITEM}: voice input {_on(voice_input)}, the Voice "
            f"Assistant {_on(assistant)}, the Project Launcher "
            f"{_on(launcher)}.")
        if voice_input:
            record.done.append(f"To speak to Claudio, {key.press()} with a "
                               "Claudio window in front and say your message.")
        if assistant:
            record.done.append("To talk to the Voice Assistant from anywhere, "
                               f"{key.press()} and start with Hey Claudio, "
                               "as in Hey Claudio, what time is it.")
            # The summary says how to use it, so the Assistant's own welcome
            # would repeat it, spoken over whatever is on screen as it starts.
            settings.VOICE_WELCOME.save(False)
        if voice.outcome == NOT_READY:
            record.later.append(
                "The voice download, which did not finish. To try again, "
                f"choose Download missing voice files in {_SETTINGS_ITEM}, "
                "under Voice.")

    def _settle_interrupted(self):
        """The permission Claudio was quit during, as macOS quits it to apply
        Screen Recording: done if it is on now, otherwise asked again."""
        key, self.record.asking = self.record.asking, None
        step = next((step for step in permissions.every_step()
                     if step.key == key), None)
        if step is None:
            return
        try:
            given = step.granted() is True
        except Exception:  # noqa: BLE001 - asked again, as if not given
            given = False
        log(f"setup: {key} was being asked as Claudio quit; "
            f"{'given' if given else 'asked again'}", name="setup")
        if given:
            self.record.done.append(step.reopened or step.done)
            self.record.answered.append(key)
            step.offered()
            self.record.news = (f"Claudio has been reopened, and {step.title} "
                                "is on.")
        else:
            self.record.news = (f"Claudio has been reopened, but {step.title} "
                                "is not on yet, so it is asked for again.")
        self.record.save()

    def _permissions_done(self):
        if not self:
            return
        settings.PERMISSIONS_OFFERED.save(True)
        wx.CallAfter(self._advance)

    # ---- the window's states -----------------------------------------------

    def _stopped(self, text):
        """A step setup cannot finish without did not happen: `text` says
        which, and what Continue setup does."""
        log(f"setup: stopped: {text}", name="setup")
        self._running = False
        self.SetTitle(TITLE)
        set_wrapped(self.status, text, self.FromDIP(_WRAP_DIP))
        self.status.Show()
        self.button.SetLabel("&Continue setup")
        self.Layout()
        self.Fit()
        self.say(text)

    def _summary(self):
        """The summary, then the first project window unless it was
        Escaped or Claudio has to be reopened. Setup is done either way."""
        self._running = False
        self.SetTitle(TITLE)
        self._summary_open = True
        log("setup: summary: " + " | ".join(self.record.summary().split("\n\n")),
            name="setup")
        SetupRecord.clear()
        reopen = self.record.reopen and not self.record.restart
        dlg = SummaryDialog(
            self, self.record,
            before_start=(lambda done: self._on_start(True, done))
            if reopen else None)
        try:
            start = (dlg.ShowModal() == wx.ID_OK
                     and not self.record.restart)
        finally:
            dlg.Destroy()
        log(f"setup: summary closed with "
            f"{'Start Claudio' if start else 'Close'}", name="setup")
        self._focus_log.close()
        if start and not reopen:
            self._on_start(False, None)
        self.Destroy()

    # ---- events --------------------------------------------------------------

    def _carry_on(self, event):
        event.Skip()
        if event.IsShown():
            self.Unbind(wx.EVT_SHOW, handler=self._carry_on)
            log("setup: carrying on after a reopen", name="setup")
            wx.CallAfter(self._on_button, None)

    def _on_button(self, _event):
        if self._running:
            return
        log(f"setup: {self.button.GetLabel().replace('&', '')} pressed",
            name="setup")
        self._running = True
        wx.CallAfter(self._advance)

    def _on_key(self, event):
        if event.GetKeyCode() == wx.WXK_ESCAPE:
            self.Close()
            return
        event.Skip()

    def _on_destroy(self, event):
        if event.GetEventObject() is self:
            system_quit.stop()
        event.Skip()

    def _on_system_quit(self):
        """Ends the process at once. Setup's modal dialogs may be up, and
        unwinding them first would let the next step open; nothing else
        runs during setup, and what it has done is saved."""
        log("setup: the system is quitting Claudio", name="setup")
        self.record.save()
        os._exit(0)

    def _on_close(self, event):
        if event.CanVeto() and not self._leave():
            event.Veto()
            return
        self._focus_log.close()
        self.Destroy()

    def _leave(self):
        dlg = wx.MessageDialog(
            self,
            "Claudio is not set up yet. If you leave now, setup carries on "
            "from where it stopped the next time you open Claudio.",
            "Leave setup?", wx.YES_NO | wx.NO_DEFAULT | wx.ICON_QUESTION)
        dlg.SetYesNoLabels("&Leave setup", "&Carry on")
        try:
            return dlg.ShowModal() == wx.ID_YES
        finally:
            dlg.Destroy()

    def _on_activate(self, event):
        if event.GetActive():
            # Back in front between steps, perhaps with Accessibility newly
            # allowed, which a Mac's focus log needs to watch anything.
            self._focus_log.watch()
        # Activated behind one of its own dialogs, as when the foreground
        # arrives late on a slow first start: the dialog has the keyboard, so
        # it is what should be announced.
        if event.GetActive() and chrome.behind_a_modal(self):
            wx.CallAfter(chrome.forward_to_modal, self)
        event.Skip()


def _permission_steps():
    """The permissions the features now on need, as saved by the features
    step or left as they were."""
    saved = settings.read_all()
    return permissions.steps(
        voice=settings.VOICE_INPUT.get(saved),
        assistant=settings.ASSISTANT.get(saved),
        self_drive=features.SELF_DRIVE)


def _on(value):
    return "on" if value else "off"
