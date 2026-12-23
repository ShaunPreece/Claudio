"""First-run setup's permissions step (`permissions`): each permission the
chosen features need, explained in a dialog of its own before the system's
prompt, with Continue to ask and Skip to leave it for later.

A STEP'S DIALOG STAYS UP WHILE ITS REQUEST IS MADE, and the next step's
replaces it once the answer is in. A dialog closed before its request leaves
the setup window in front in between, which VoiceOver reads at every step.
The system's prompt opens over the dialog, and the dialog closes only once
Claudio is the active app again, which it is once the prompt is answered
(`_when_back`), so no dialog of Claudio's ever opens over a prompt and
leaves it behind.

A PERMISSION TURNED ON IN THE SYSTEM'S SETTINGS (`Step.in_settings`) has a
waiting dialog over the step's, which watches for it and closes by itself,
bringing Claudio back, so the user is never left in System Settings
wondering whether it worked. The request is made once that dialog is up.
A modal dialog floats above other apps' windows on a Mac, so the request
puts Claudio's dialogs back at the ordinary level and brings the system's
prompt, or the settings page, in front of them (`foreground.make_way`).

TEXT IS STATIC PARAGRAPHS STRAIGHT ON THE DIALOG, read in full as it opens
(`ui.paragraphs.add_paragraphs`), as in the rest of setup.
"""

import time

import wx

import foreground
import permissions
from applog import log
from ui.dark_mode import ThemedDialog
from ui.paragraphs import add_paragraphs
from ui.worker import run_off_ui


_WRAP_DIP = 520

# Picked: long enough for the system's prompt to appear and take the front
# after the request, so its absence is not mistaken for an answer.
PROMPT_APPEARS_S = 1.5
POLL_MS = 250
# How long the system's prompt is looked for to bring it forward. Picked,
# well past the moment or two macOS takes to open it.
PROMPT_WITHIN_S = 10
# How long with no window from the system before the settings page is opened
# instead (`Step.open_settings`). The prompt takes 0.3 s and the Accessibility
# page 1.8 s on macOS 26.
OPEN_SETTINGS_AFTER_S = 4
# How often a permission switched on in the system's settings is looked for.
WATCH_MS = 500
# How long the settings page is looked for to put the keyboard on Claudio's
# switch: the user first answers macOS's prompt, which opens the page.
SWITCH_WITHIN_S = 60
# How long macOS's offer to quit Claudio is looked for once one with
# `restart` is on. It opens about 1.3 s after the switch is turned on.
QUIT_OFFER_WITHIN_S = 4
# How long Claudio stays back once the offer is answered, for the quit
# Quit and Reopen sends. Picked.
QUIT_ARRIVES_MS = 1500


class StepDialog(ThemedDialog):
    """One permission: why it is needed and what Continue does. Continue
    calls `on_continue(self)`, which ends the dialog with wx.ID_OK once the
    request is answered; Skip and Escape end it with wx.ID_CANCEL."""

    def __init__(self, parent, title, text, on_continue):
        super().__init__(parent, title=title)
        self._on_continue = on_continue
        self._asking = False
        sizer = wx.BoxSizer(wx.VERTICAL)
        add_paragraphs(self, sizer, text, wrap_dip=_WRAP_DIP, border=12)
        row = wx.BoxSizer(wx.HORIZONTAL)
        row.AddStretchSpacer()
        # Created first, so it is where focus lands as the dialog opens. Its
        # own id: wx.ID_OK would end the dialog before the request is made.
        go = wx.Button(self, wx.ID_ANY, "&Continue")
        go.SetDefault()
        go.Bind(wx.EVT_BUTTON, self._continue)
        row.Add(go, 0, wx.ALL, 5)
        row.Add(wx.Button(self, wx.ID_CANCEL, "&Skip"), 0, wx.ALL, 5)
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 7)
        self.SetSizer(sizer)
        sizer.SetSizeHints(self)
        self.CentreOnParent()
        self.SetEscapeId(wx.ID_CANCEL)

    def _continue(self, _event):
        # Once: a second press while macOS asks would ask twice. Escape is
        # left alone, so the step can still be left.
        if not self._asking:
            self._asking = True
            self._on_continue(self)


class WaitDialog(ThemedDialog):
    """Waits for a permission to be switched on in the system's settings,
    making the request once it is up. Ends wx.ID_OK once `granted()` is
    true, wx.ID_CANCEL for Skip or Escape."""

    def __init__(self, parent, step):
        super().__init__(parent, title=f"Waiting for {step.title}")
        self._step = step
        sizer = wx.BoxSizer(wx.VERTICAL)
        add_paragraphs(self, sizer, "\n\n".join([
            f"Turn on Claudio in System Settings, {step.title}, then come "
            "back. This window closes by itself once it sees it is on.",
            "To leave it for later, press Skip.",
        ]), wrap_dip=_WRAP_DIP, border=12)
        row = wx.BoxSizer(wx.HORIZONTAL)
        row.AddStretchSpacer()
        # A second control beside Skip, so Tab moves and is heard; it also
        # brings back a settings page closed too soon.
        again = wx.Button(self, wx.ID_ANY, "&Ask again")
        again.Bind(wx.EVT_BUTTON, lambda _event: self._ask())
        row.Add(again, 0, wx.ALL, 5)
        row.Add(wx.Button(self, wx.ID_CANCEL, "&Skip"), 0, wx.ALL, 5)
        sizer.Add(row, 0, wx.EXPAND | wx.ALL, 7)
        self.SetSizer(sizer)
        sizer.SetSizeHints(self)
        self.CentreOnParent()
        self.SetEscapeId(wx.ID_CANCEL)
        self._timer = wx.Timer(self)
        self._asking = None
        self._fronting = None
        self._checking = False
        self._pointing = None
        self._holding = None
        self.Bind(wx.EVT_TIMER, self._check, self._timer)
        self.Bind(wx.EVT_SHOW, self._on_show)
        self.Bind(wx.EVT_WINDOW_DESTROY, self._on_destroy)

    def _on_show(self, event):
        # Started as it is shown, never built: a request made, or a timer
        # left running, by a dialog never put on screen fires later against
        # whatever is there then.
        if event.IsShown() and self._asking is None:
            # Once the dialog is up and read, so the system's dialog opens
            # over it rather than under it.
            self._asking = wx.CallLater(int(PROMPT_APPEARS_S * 1000),
                                        self._ask)
            self._timer.Start(WATCH_MS)
        event.Skip()

    def _ask(self):
        if not self:
            return
        _log(f"{self._step.key}: asked, waiting for it in System Settings")
        self._front_prompt(foreground.make_way(), time.monotonic())
        self._point_at_switch(time.monotonic())
        if self._step.on_main:
            try:
                self._step.ask()
            except Exception as exc:  # noqa: BLE001 - logged; the user can Skip
                _log(f"{self._step.key}: asking failed: {exc!r}")
        else:
            run_off_ui(self._step.ask, lambda _result: None,
                       lambda exc: _log(f"{self._step.key}: asking failed: "
                                        f"{exc!r}"),
                       owner=self, name=f"permission-{self._step.key}")

    def _front_prompt(self, before, asked_at, page_opened=False):
        """The system's prompt, or the settings page, brought in front of
        this dialog as it opens: a prompt from a process that does not
        activate itself otherwise opens behind and stays there. With no
        window at all, the settings page is opened instead."""
        if self._fronting is not None:
            self._fronting.Stop()
            self._fronting = None
        if not self:
            return
        if foreground.bring_new_forward(before):
            _log(f"{self._step.key}: macOS's window brought forward after "
                 f"{time.monotonic() - asked_at:.1f}s")
            return
        waited = time.monotonic() - asked_at
        if waited >= PROMPT_WITHIN_S:
            _log(f"{self._step.key}: no window from macOS within "
                 f"{PROMPT_WITHIN_S}s")
            return
        if (not page_opened and waited >= OPEN_SETTINGS_AFTER_S
                and self._step.open_settings is not None):
            page_opened = True
            _log(f"{self._step.key}: no prompt after {waited:.1f}s, opening "
                 f"the settings page")
            try:
                self._step.open_settings()
            except Exception as exc:  # noqa: BLE001 - logged; the user can Skip
                _log(f"{self._step.key}: opening the page failed: {exc!r}")
        self._fronting = wx.CallLater(POLL_MS, self._front_prompt, before,
                                      asked_at, page_opened)

    def _point_at_switch(self, since):
        """Once the settings page is in front, the keyboard on Claudio's
        switch there (`Step.point_at_switch`), off the GUI thread as it
        reads another app."""
        if self._pointing is not None:
            self._pointing.Stop()
            self._pointing = None
        if not self or time.monotonic() - since >= SWITCH_WITHIN_S:
            return

        def pointed(done):
            if done:
                _log(f"{self._step.key}: keyboard put on Claudio's switch "
                     f"after {time.monotonic() - since:.1f}s")
            else:
                self._pointing = wx.CallLater(POLL_MS, self._point_at_switch,
                                              since)

        run_off_ui(self._step.point_at_switch, pointed,
                   lambda exc: _log(f"{self._step.key}: switch not reached: "
                                    f"{exc!r}"),
                   owner=self, name=f"permission-switch-{self._step.key}")

    def _check(self, _event):
        # One read at a time: a slow one must not pile up behind the timer.
        if not self._checking:
            self._checking = True
            run_off_ui(self._step.granted, self._checked, self._not_read,
                       owner=self, name=f"permission-check-{self._step.key}")

    def _not_read(self, exc):
        self._checking = False
        log(f"permissions: {self._step.key} not read: {exc!r}", name="setup")

    def _checked(self, given):
        self._checking = False
        if given and self._timer.IsRunning():
            self._timer.Stop()
            _log(f"{self._step.key}: seen granted")
            if self._step.restart:
                self._hold_back(time.monotonic(), False)
            else:
                self._come_back()

    def _hold_back(self, since, seen):
        """MACOS OFFERS TO QUIT CLAUDIO a moment after one with `restart` is
        turned on. Coming forward at once puts Claudio's next dialog over
        that offer, and its Quit and Reopen then quits whatever Claudio has
        opened since. So Claudio stays back until the offer is answered:
        Quit and Reopen ends this process, and setup carries on after the
        reopen; Later lets it come back here."""
        self._holding = None
        if not self:
            return
        waited = time.monotonic() - since

        def read(offered):
            if not self:
                return
            if offered or (not seen and waited < QUIT_OFFER_WITHIN_S):
                if offered and not seen:
                    _log(f"{self._step.key}: macOS offers to quit Claudio")
                self._holding = wx.CallLater(POLL_MS, self._hold_back, since,
                                             seen or offered)
                return
            if seen:
                # Quit and Reopen also takes the offer away, and its quit
                # arrives a moment later (`system_quit`), ending Claudio
                # before the next step opens.
                _log(f"{self._step.key}: macOS's offer answered")
                self._holding = wx.CallLater(QUIT_ARRIVES_MS, self._come_back)
                return
            self._come_back()

        run_off_ui(self._step.quit_offered, read, lambda _exc: read(False),
                   owner=self, name=f"permission-offer-{self._step.key}")

    def _come_back(self):
        self._holding = None
        if not self:
            return
        # Back in front from System Settings, where the user is, so the
        # next step is heard rather than opened behind.
        foreground.bring_own_forward(self)
        self.EndModal(wx.ID_OK)

    def stop_watching(self):
        """Called as its answer is in, before it is destroyed. WAITING FOR
        DESTRUCTION IS TOO LATE on a Mac: the timer's next tick reaches the
        destroyed dialog and crashes the app, a segfault in wxTimer's
        SendEvent."""
        self._timer.Stop()
        for pending in (self._asking, self._fronting, self._pointing,
                        self._holding):
            if pending is not None:
                pending.Stop()

    def _on_destroy(self, event):
        if event.GetEventObject() is self:
            self.stop_watching()
        event.Skip()


class Answers:
    """What the steps have come to: `done` and `later`, sentences for setup's
    summary; `answered`, the keys of the steps put to the user; `asking`,
    the key of the one up now; `reopen`, whether one given takes effect
    only once Claudio is reopened; `settings_was_open`, whether the
    system's settings app was open before the first step that needed it,
    None until then. `save()` follows every change, so setup
    can keep them across a reopen."""

    def __init__(self):
        self.done = []
        self.later = []
        self.answered = []
        self.asking = None
        self.reopen = False
        self.settings_was_open = None

    def save(self):
        pass


class PermissionSetup:
    """Runs `steps` in turn over `parent`, recording each in `answers` (an
    `Answers`), then calls `finished()`. `alone` is one permission asked
    for from App settings, with no count in its title and no word about
    setup. `news` opens the first step's text."""

    def __init__(self, parent, steps, finished, alone=False, answers=None,
                 news=""):
        self._parent = parent
        self._alone = alone
        self._steps = list(steps)
        self._finished = finished
        self._answers = answers if answers is not None else Answers()
        self._index = 0
        # Said at the start of the next step's text: an announcement as the
        # waiting dialog closes would be cut off by the next dialog opening.
        self._news = news

    def start(self):
        _log(("one, from App settings: " if self._alone else "setup: ")
             + ", ".join(f"{step.key} {_state(step)}" for step in self._steps))
        wx.CallAfter(self._next)

    def _next(self):
        if not self._parent:
            return
        answers = self._answers
        if self._index >= len(self._steps):
            _log(f"finished: {len(answers.answered)} answered")
            close_settings_if_opened(answers)
            self._finished()
            return
        step = self._steps[self._index]
        self._index += 1
        answers.asking = step.key
        answers.save()
        dlg = StepDialog(self._parent, self._title(step), self._text(step),
                         lambda dialog: self._continue(step, dialog))
        self._news = ""
        try:
            answered = dlg.ShowModal() == wx.ID_OK
        finally:
            dlg.Destroy()
        step.offered()
        if not answered:
            _log(f"{step.key}: Skip")
            answers.later.append(step.later)
        answers.answered.append(step.key)
        answers.asking = None
        answers.save()
        wx.CallAfter(self._next)

    def _continue(self, step, dialog):
        """Continue pressed: ask, with the step's dialog still up, and end it
        once the answer is in."""
        _log(f"{step.key}: Continue, {_state(step)} before asking")
        if step.in_settings:
            wx.CallAfter(self._wait, step, dialog)
        elif step.on_main:
            try:
                step.ask()
            except Exception as exc:  # noqa: BLE001 - logged; counted as asked
                _log(f"{step.key}: asking failed: {exc!r}")
            _when_back(dialog, lambda: self._asked(step, dialog))
        else:
            asked_at = time.monotonic()

            def answered(_result):
                _log(f"{step.key}: the request returned after "
                     f"{time.monotonic() - asked_at:.1f}s")
                # The prompt has been answered: nothing more is coming up.
                _when_back(dialog, lambda: self._asked(step, dialog),
                           settle=0)

            def failed(exc):
                _log(f"{step.key}: asking failed: {exc!r}")
                _when_back(dialog, lambda: self._asked(step, dialog),
                           settle=0)

            run_off_ui(step.ask, answered, failed, owner=dialog,
                       name=f"permission-{step.key}")

    def _title(self, step):
        if self._alone:
            return step.title
        return (f"Permissions, {self._index} of {len(self._steps)}: "
                f"{step.title}")

    def _text(self, step):
        parts = [self._news] if self._news else []
        if self._index == 1 and not self._alone:
            parts.append(
                "macOS asks before an app can use some things. Claudio asks "
                f"for {_count(len(self._steps))} now, one at a time, so none "
                "of them comes up in the middle of something else later. You "
                "can skip any of them.")
        parts += [step.why, step.how]
        return "\n\n".join(parts)

    def _wait(self, step, dialog):
        """Over the step's dialog, so the setup window never comes between
        them."""
        if self._answers.settings_was_open is None:
            self._answers.settings_was_open = permissions.settings_open()
            self._answers.save()
        wait = WaitDialog(dialog, step)
        try:
            given = wait.ShowModal() == wx.ID_OK
        finally:
            wait.stop_watching()
            wait.Destroy()
        # Skip can be pressed after the switch was turned on, in the seconds
        # before the wait sees it and closes itself.
        if given or _granted(step) is True:
            _log(f"{step.key}: seen granted")
            self._given(step)
            self._news = f"{step.title} is on."
        else:
            _log(f"{step.key}: the wait was skipped")
            self._answers.later.append(step.later)
        if dialog:
            dialog.EndModal(wx.ID_OK)

    def _given(self, step):
        """One that takes effect only in a new process, given while this one
        runs, asks for Claudio to be reopened (`Answers.reopen`), and its
        sentence says it works from then."""
        if step.restart:
            self._answers.reopen = True
            self._answers.done.append(step.reopened or step.done)
        else:
            self._answers.done.append(step.done)

    def _asked(self, step, dialog):
        """The request has been made. Where the system says, the answer is
        recorded; where it will not, Continue is taken as agreeing."""
        given = _granted(step)
        _log(f"{step.key}: {_state(step)} after asking")
        if given is False:
            self._answers.later.append(step.later)
        else:
            self._given(step)
        if dialog:
            dialog.EndModal(wx.ID_OK)


def _granted(step):
    """The step's `granted()`, or False when it cannot be read."""
    try:
        return step.granted()
    except Exception as exc:  # noqa: BLE001 - logged; counted as not given
        log(f"permissions: {step.key} not read: {exc!r}", name="setup")
        return False


def close_settings_if_opened(answers):
    """The system's settings app closed, if the steps opened it, so the
    user is not left with it open behind Claudio."""
    if answers.settings_was_open is False:
        _log("closing System Settings, which the steps opened")
        try:
            permissions.close_settings()
        except Exception as exc:  # noqa: BLE001 - only tidying
            _log(f"System Settings not closed: {exc!r}")


def _when_back(window, then, settle=PROMPT_APPEARS_S):
    """`then()` once the system's prompt has had `settle` seconds to appear
    and Claudio is the active app again, which it is once the prompt is
    answered."""
    started = time.monotonic()

    def poll():
        if not window:
            return
        if (time.monotonic() - started >= settle
                and wx.GetApp().IsActive()):
            _log(f"Claudio in front again after "
                 f"{time.monotonic() - started:.1f}s")
            then()
            return
        wx.CallLater(POLL_MS, poll)

    wx.CallLater(POLL_MS, poll)


def _log(line):
    """setup.log, where a first run can be followed after the fact: which
    dialogs opened, what was answered and how long macOS took."""
    log(f"permissions: {line}", name="setup")


def _state(step):
    try:
        return {True: "granted", False: "not granted"}.get(step.granted(),
                                                           "not known")
    except Exception as exc:  # noqa: BLE001 - only for the log
        return f"not read ({exc!r})"


def _count(number):
    words = {1: "one thing", 2: "two things", 3: "three things",
             4: "four things", 5: "five things", 6: "six things"}
    return words.get(number, f"{number} things")
