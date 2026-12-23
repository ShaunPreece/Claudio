"""Keeping Claudio itself up to date, from the main window: the start-up check,
the decision, the download and the hand-off to the installer.

NOT ui/claude_updates.py, which is the same shape for a different thing: that
one moves the user's Claude Code, this one moves Claudio.

WHAT THIS FILE OWNS is when to ask, how to tell the user, and how to carry
the download, the check and the hand-off inside the one dialog the decision
was made in. The index format, the signature check, the version comparison,
the download and every sentence belong to the `selfupdate` package, which has
no wx in it, so its unit tests cover them without a window or a server.

THE RULE THE WHOLE FEATURE IS BUILT ON: checking is automatic, installing
never is. An app that rearranges itself unannounced is worst for a
screen-reader user, who finds out by walking into the change.

WHEN IT CHECKS: once as Claudio starts, meaning the first project window to
open while no other is open (`peers.project_window_elsewhere`), with one retry
for a network not up yet at sign-in; and whenever the user asks, with F12.
The background Claudio never checks.

HOW AN UNASKED ANSWER REACHES THE USER: the decision dialog, in the window,
once it is in front, settled, idle and not under another dialog
(`ask_waiting`). Never a notice or a spoken line: either is gone before a
screen reader user can act on it, and a line read over a reply is lost with
it. The same applies to the dialog the first launch after an update opens.
"""

import datetime
import os
import shutil
import sys
import time

import wx

import autostart
import paths
import peers
import settings
from selfupdate import check as checks
from selfupdate import checker, downloader, phrases, restart
from selfupdate import installer as update_installer
from selfupdate.restart import FOLDER_ARG, RESUME_ARG
from selfupdate.versions import UpdateVersion
from ui import window_chrome as chrome
from ui.app_update_dialog import SKIP, AppUpdateDialog
from ui.spoken_steps import SpokenSteps
from ui.worker import run_off_ui
from version import __version__


# The Help menu's item. The mnemonic is D, not U: the menu already has &User
# guide. Every sentence that tells the user to choose it says so through
# `phrases.WHERE`, which is the same label without the mnemonic marker.
CHECK_ITEM_MENU = "Check for Claudio up&dates"

# The heading every sentence here is written under, rather than the System
# one `notify` defaults to. Claude Code has an update check of its own that
# writes into the same conversation, and "Claude is up to date" against
# "You are running Claudio 1.28.0" is a difference nobody should have to
# catch from the sentence alone. See chat.model.SPEAKERS.
SPEAKER = "Claudio update"

# How long a check may run before it is worth saying that it is running.
#
# MEASURED, not picked: a check against the real bucket answers in 50 to 100
# ms, so the usual outcome is ONE sentence rather than two. Two have to be far
# enough apart as well: a screen reader can drop one of two notifications
# raised together. Only a slow or dead connection reaches this, and that is
# the case where silence reads as the app ignoring the key.
PROGRESS_AFTER_MS = 500

# How long after a window opens before the start-up check, or a dialog it
# found, may arrive. The welcome and the Claude Code notice own those first
# seconds, and a dialog opened over the welcome cuts it off.
SETTLE_MS = 4000

# How long after a start-up check that could not reach the server before the
# one retry. Started at sign-in, a window can come up before the network does.
RETRY_MS = 60_000

# What the start-up check's worker returns when another project window is
# open, so Claudio is not starting and there is nothing to check.
_NOT_STARTING = object()

# The installer's own log, replaced by each install: the only record of why
# one stopped or failed. Not setup.log, which is first-run setup's.
UPDATE_LOG = "update.log"



def running_version():
    """The version actually running, or None for a build whose own version
    cannot be read. That case stops the check entirely: offering an update on
    the strength of "we do not know what this is" would be the one way this
    feature could talk somebody into replacing a working app for no reason."""
    return UpdateVersion.parse(__version__)


def checks_at_start(saved=None):
    """Whether Claudio looks for a new version as it starts. A settings file
    from before this switch carries a schedule instead, where 0 was "only when
    I ask", which reads as off."""
    if saved is None:
        saved = settings.read_all()
    if settings.APP_UPDATE_AT_START.is_saved(saved):
        return settings.APP_UPDATE_AT_START.get(saved)
    if settings.APP_UPDATE_OLD_SCHEDULE.is_saved(saved):
        return settings.APP_UPDATE_OLD_SCHEDULE.get(saved) != 0
    return settings.APP_UPDATE_AT_START.default


def last_checked_date():
    """The day of the last check, or None if Claudio has never managed one.
    A date rather than the epoch seconds that are stored, because the only
    thing it is used for is the settings page saying how long ago it was."""
    stamp = settings.APP_UPDATE_LAST_CHECKED.get()
    if stamp <= 0:
        return None
    return datetime.date.fromtimestamp(stamp)


class AppUpdates:
    """One per window. Every Claudio window is its own process, so what is
    held here is this window's and the shared answers live in settings.json.
    """

    def __init__(self, frame):
        self.frame = frame
        # A check or a download is in flight. Guards the one case that is
        # actually confusing: asking again while a download runs, which
        # without this would start a second one. The network call only, never
        # the decision dialog: held across that, Install returns silently.
        self.busy = False
        # Whether the user is waiting on the check under way, having started
        # it or pressed F12 during it.
        self._asked = False
        # The version found by the last check and not yet acted on, so the
        # menu item opens the decision straight away instead of going back to
        # the network for an answer it already has.
        self.offer = None
        # The decision dialog while it is up, which from Install onwards is
        # the progress view as well: the whole update happens inside it.
        self.dialog = None
        self._settle = None
        self._progress = None
        self._retry = None
        # The window has opened and had its say, so a dialog may arrive.
        self._settled = False
        # Waiting for `ask_waiting`: the version the start-up check found, and
        # the version the last update installed, for its dialog.
        self._waiting_offer = None
        self._updated_to = None
        # What the progress view says, each line heard out before the next.
        self._spoken = SpokenSteps(lambda: self.dialog)
        # Set from the dialog as it closes: the user pressed a button that
        # still offered to cancel, which is a cancel however far the download
        # had got. See `_hand_over`.
        self._cancelled = False
        # Focus has already been moved into the conversation for the request
        # in hand, so nothing more may move it. See `_say`.
        self._parked = True

    def close(self):
        """Called as the window closes. The work here runs on timers and
        worker threads whose results come back through wx.CallAfter, and a
        closing frame still answers True to `bool` until wx deletes it at the
        next idle, so every path that touches the frame checks this None
        instead."""
        for timer in (self._settle, self._progress, self._retry):
            if timer is not None:
                timer.Stop()
        self._settle = self._progress = self._retry = None
        self._spoken.close()
        self.frame = None

    # ---- the start-up check ----------------------------------------------

    def start(self):
        """Ask what the last update left to say, then make the start-up
        check. Called once a project window has finished opening.

        A window reopening its conversation settles from the end of the load,
        not from the launch: the load ends by announcing itself, and a dialog
        opened in the same moment cuts that off."""
        self.frame.history.when_loaded(self._settle_then_check)

    def _settle_then_check(self):
        if self.frame is None:
            return
        self._settle = wx.CallLater(SETTLE_MS, self._at_launch)

    def _at_launch(self):
        self._settle = None
        if self.frame is None:
            return
        self._settled = True
        self.ask_waiting()
        # A dev run is not the user's installed copy, and an update started
        # from one would replace the installed Claudio from a window that is
        # not it. The menu item still works, which is how a published build
        # gets tested.
        if not getattr(sys, "frozen", False) or not checks_at_start():
            return
        self._start_check(asked=False)

    def _retry_check(self):
        self._retry = None
        if self.frame is not None and not self.busy:
            self._start_check(asked=False, retrying=True)

    def ask_waiting(self):
        """Open what is waiting to be asked: the dialog after an update, else
        the version the start-up check found. Only with this window in front,
        settled, Claude not replying, and no dialog open over it; the frame
        calls again when the window comes to the front and when a reply ends.
        Each is asked once: Later leaves an offer for F12, not for the next
        time the window comes forward. True when a question is on its way,
        so the frame opens nothing else over it."""
        if not self._ready_to_ask():
            return False
        if self._updated_to is not None:
            version, self._updated_to = self._updated_to, None
            # Deferred: this can be called from the window's activation, and
            # a dialog opened inside that event arrives before Windows has
            # finished handing the window the keyboard.
            wx.CallAfter(self._show_updated, version)
            return True
        if self._waiting_offer is not None:
            offer, self._waiting_offer = self._waiting_offer, None
            wx.CallAfter(self._ask_offer, offer)
            return True
        return False

    def _ready_to_ask(self):
        frame = self.frame
        if frame is None or not self._settled or self.dialog is not None:
            return False
        if not frame.IsShown() or not frame.in_front:
            return False
        if chrome.behind_a_modal(frame):
            return False
        return not (frame.engine and frame.engine.is_busy())

    def _ask_offer(self, offer):
        """The start-up check's version, unless the window stopped being
        ready since it was queued, in which case it waits again."""
        if self.frame is None:
            return
        if not self._ready_to_ask():
            self._waiting_offer = offer
            return
        if self.offer is not None:
            self._decide(self.offer)

    def _show_updated(self, version):
        """The first launch after an update that took: the new version, then
        a request for support, landing on Support this project. A message box
        rather than a TextDialog, because it is short and has to be read
        whole as it opens with focus on its button."""
        if self.frame is None:
            return
        if not self._ready_to_ask():
            self._updated_to = version
            return
        dialog = wx.MessageDialog(self.frame, phrases.updated(version),
                                  phrases.UPDATED_TITLE,
                                  wx.OK | wx.CANCEL | wx.ICON_INFORMATION)
        dialog.SetOKCancelLabels("&Support this project", "&Close")
        try:
            answer = dialog.ShowModal()
        finally:
            dialog.Destroy()
        if self.frame is None:
            return
        if answer == wx.ID_OK:
            self.frame.open_support_page()
        # A start-up check that answered while this was open asks now.
        self.ask_waiting()

    # ---- the check -------------------------------------------------------

    def on_check(self, _event=None):
        """The Help menu item and F12.

        DEFERRED OUT OF THE EVENT. Activating a MENU ITEM runs this inside
        Windows' teardown of menu mode, which has still to hand keyboard focus
        back to the window, so anything said from in there arrives behind the
        menu closing and focus coming back. F12 has no teardown; one turn of
        the event loop later, both arrive in the same state."""
        wx.CallAfter(self._check_now)

    def _check_now(self):
        """Opens the decision if a version is already waiting, otherwise goes
        and looks: the user only ever wants the answer, not to choose which
        question they are asking."""
        if self.frame is None:
            return
        self._parked = False
        if self.busy:
            # Its answer is theirs now, even from a check they did not start.
            self._asked = True
            self._say(phrases.ALREADY_CHECKING)
            return
        if self.offer is not None:
            self._decide(self.offer)
            return
        self.frame.set_status("Checking for a Claudio update...")
        # SAID ONLY IF THE CHECK IS SLOW. See PROGRESS_AFTER_MS: a check that
        # answers normally beats this, so the user hears the answer and
        # nothing else.
        self._progress = wx.CallLater(PROGRESS_AFTER_MS, self._say,
                                      phrases.CHECKING)
        self._start_check(asked=True)

    def _write(self, text):
        """One line of the conversation, under this feature's own heading."""
        self.frame.notify(text, speaker=SPEAKER)

    def _say(self, text):
        """Answer something the user asked for, and PARK FOCUS ON THE ANSWER.

        Choosing the menu item or pressing the key leaves a queue of focus
        announcements behind it: the menu closing, the window title, the
        document, the message box. A sentence spoken after all of that reaches
        somebody who has already tabbed on. Moving focus into the conversation
        cuts that queue short and leaves the user standing on the line, so it
        can be read again rather than caught once.

        FOCUS MOVES ONCE PER REQUEST, for whichever sentence comes first. A
        check can take up to half a minute, and taking the keyboard back after
        the user has gone back to typing would be worse than being missed."""
        self._write(text)
        if not self._parked:
            self._parked = True
            self.frame.transcript.focus_last()

    def _start_check(self, asked, retrying=False):
        self.busy = True
        self._asked = asked
        running = running_version()
        skipped = settings.APP_UPDATE_SKIPPED.get()

        def work():
            # The first look of the start-up check is the one that decides
            # whether Claudio is starting at all: a window opened beside
            # another has nothing to check.
            if not asked and not retrying and peers.project_window_elsewhere():
                return _NOT_STARTING
            result = checker.run(running, skipped)
            if result.verdict != checks.COULD_NOT_CHECK:
                settings.APP_UPDATE_LAST_CHECKED.save(time.time())
            return result

        run_off_ui(work,
                   lambda result: self._checked(result, running, asked,
                                                retrying),
                   lambda exc: self._checked(
                       checks.CheckResult(checks.COULD_NOT_CHECK), running,
                       asked, retrying),
                   owner=self.frame, name="claudio-update-check")

    def _checked(self, result, running, asked, retrying=False):
        if self.frame is None:
            return
        if self._progress is not None:
            # The answer beat the "still checking" line, which is the normal
            # case. Stopped rather than left to fire alongside the answer: a
            # screen reader can drop one of two lines raised together.
            self._progress.Stop()
            self._progress = None
        self.busy = False
        asked = asked or self._asked
        self._asked = False
        if result is _NOT_STARTING and asked:
            # Nothing has been checked yet, and now somebody wants to know.
            self._start_check(asked=True)
            return
        if result is _NOT_STARTING:
            checker.log("another window is open, so no start-up check")
            return
        self.offer = result.offer
        if asked:
            self.frame.show_state()

        if result.offer is not None:
            if asked:
                # A user who ASKED goes straight to the decision: they chose a
                # menu item to deal with this.
                self._decide(result.offer)
            else:
                checker.log(f"version {result.offer.version} is available")
                self._waiting_offer = result.offer
                self.ask_waiting()
            return

        # Every other verdict is silent unless the user asked, because none of
        # it is theirs to act on.
        if not asked:
            if result.verdict == checks.COULD_NOT_CHECK and not retrying:
                self._retry = wx.CallLater(RETRY_MS, self._retry_check)
            return
        if result.verdict == checks.SKIPPED:
            # The skip silences the automatic check only. A user who asks is
            # offered the skipped version like any other.
            self._decide(result.index)
        elif result.verdict == checks.UP_TO_DATE and running is not None:
            self._say(phrases.up_to_date(running))
        elif result.verdict == checks.NOT_PUBLISHED:
            self._say(phrases.NOT_PUBLISHED)
        else:
            self._say(phrases.COULD_NOT_CHECK)

    # ---- the decision ----------------------------------------------------

    def _decide(self, offer):
        """The decision, and everything that follows it, in ONE dialog: Install
        does not close it. `ui.app_update_dialog` says why."""
        running = running_version()
        if running is None:
            return
        self._cancelled = False
        # Being asked now, so not again when a reply ends or the window comes
        # forward.
        self._waiting_offer = None
        self.dialog = AppUpdateDialog(
            self.frame,
            phrases.confirm_title(offer.version),
            phrases.confirm_heading(offer.version),
            phrases.confirm_body(running, offer, datetime.date.today(),
                                 resumes=RESUME_ARG in self._restart_arguments()),
            lambda: self._install(offer),
        )
        try:
            answer = self.dialog.ShowModal()
        finally:
            # Read before the dialog goes: whether the way out was a cancel is
            # what the steps still waiting on a line need to know.
            self._cancelled = self.dialog.cancelled
            self.dialog.Destroy()
            self.dialog = None
            self._spoken.finish()

        if self.frame is None:
            return
        if answer == SKIP:
            # ONE EXACT VERSION, not "nothing newer than this". The next
            # release is a new decision.
            settings.APP_UPDATE_SKIPPED.save(str(offer.version))
            self.offer = None
            self._write(phrases.skipped(offer.version))
        # Later leaves the offer standing, so the menu item still opens this
        # without another request. Every other way out has already said what
        # happened, so all that is left is to put the keyboard back where the
        # user had it.
        self.frame.transcript.focus_input()

    # ---- the download, inside the dialog ---------------------------------

    def _show_failure(self, sentence):
        """Cancel becomes Close, and once that has been announced the reason
        is said, so it is the last thing heard."""
        self._spoken.change(lambda dialog: dialog.offer_close())
        self._spoken.say(sentence)

    def _install(self, offer):
        """Start the download. Called by the dialog when Install is pressed,
        with the dialog still up and now showing its progress view."""
        # THE FLAG COVERS THE NETWORK CALL ONLY, NEVER THE DECISION DIALOG.
        # Held across the dialog it would make Install find it already set
        # and return with no word and no log line: the whole feature, dead
        # and silent. Nothing may move this up into `_decide`.
        self.busy = True
        # WRITTEN BUT NOT SPOKEN FROM HERE. Nothing in the conversation
        # behind a modal reaches a screen reader, so the sentence the user
        # hears is the dialog's; this is the copy they can read back
        # afterwards.
        self._write(phrases.DOWNLOADING)
        self.frame.set_status("Downloading the Claudio update...")
        # Behind the Cancel button the dialog has just focused, whose
        # announcement would otherwise cut this off.
        self._spoken.change(lambda dialog: None)
        # THE DOWNLOAD STARTS ONCE THE SENTENCE HAS BEEN HEARD. Started
        # alongside it, a fast download fills the bar first, and the reader
        # reports the bar racing to 100 per cent before it says what is
        # downloading.
        self._spoken.say(phrases.DOWNLOADING,
                         then=lambda: self._start_download(offer))

    def _start_download(self, offer):
        if self.frame is None:
            return
        if self._cancelled or (self.dialog is not None
                               and self.dialog.cancelled):
            # Cancel was pressed while the sentence was being said.
            self.busy = False
            checker.log("cancelled before the download started")
            self.frame.show_state()
            self._write(phrases.CANCELLED_DOWNLOAD)
            return
        folder = paths.updates_dir()
        checker.log(f"downloading {offer.version} from {offer.url}")
        watcher = _Watcher(self, self.dialog)

        run_off_ui(lambda: downloader.download(offer, folder, watcher=watcher),
                   lambda got: self._downloaded(offer, *got),
                   lambda exc: self._downloaded(
                       offer, downloader.COULD_NOT_DOWNLOAD, None),
                   owner=self.frame, name="claudio-update-download")

    def _checking(self):
        """The bytes are in and the file on disk is being hashed.

        SAID EVEN THOUGH IT IS OVER IN A SECOND. The bar stops moving for it,
        and the one wait that shows no movement must not look like the one
        that has hung."""
        checker.log("checking the download")
        self._spoken.say(phrases.CHECKING_STAGE)

    def _downloaded(self, offer, outcome, path):
        if self.frame is None:
            return
        self.busy = False
        if outcome == downloader.READY:
            self._commit(offer, path)
            return
        if outcome == downloader.CANCELLED:
            # Not a failure: the offer still stands, and the dialog has
            # already gone, since pressing Cancel is what closed it.
            self.frame.show_state()
            self._write(phrases.CANCELLED_DOWNLOAD)
            return

        self.frame.show_state()
        # A complete file that hashes wrong is the one case the signing scheme
        # exists to catch, and calling it a network problem would hide it.
        sentence = (phrases.WRONG_CHECKSUM
                    if outcome == downloader.WRONG_CHECKSUM
                    else phrases.download_failed(outcome, paths.updates_dir()))
        self._forget_the_offer()
        self._write(sentence)
        self._show_failure(sentence)

    def _forget_the_offer(self):
        """After a download that went wrong, throw away the held offer.

        `_check_now` opens the decision straight from a remembered offer
        rather than going back to the index, so keeping one after a failure
        means the same URL is asked for on every press and only a restart
        escapes it: a republished index could never reach a running Claudio."""
        self.offer = None

    # ---- the hand-off ----------------------------------------------------

    def _commit(self, offer, installer):
        """The installer is on disk and proved. Say so, WAIT UNTIL IT HAS BEEN
        HEARD, then hand over.

        THE WARNING CANNOT BE LAUNCHED OVER. Restart Manager closes this
        window within a second of Setup starting, focus moves to whatever is
        behind it, and the reader abandons whatever it was saying mid-word, so
        a fixed pause long enough for one speech rate is too short for the
        next. The queue holds the installer until the reader has actually
        finished the sentence, and `then` is how a line reports that.

        Launching before the warning is heard loses the warning; a launch
        that fails is reported straight afterwards instead.
        """
        checker.log(f"{installer} is ready to run")
        self.frame.set_status("Installing the Claudio update...")
        self._write(phrases.INSTALLING)
        # The controls go FIRST, so the warning is said with nothing left to
        # press, and after whatever the reader says as focus leaves them.
        self._spoken.change(lambda dialog: dialog.nothing_left_to_do())
        self._spoken.say(phrases.READY_STAGE,
                        then=lambda: self._hand_over(offer, installer))

    def _hand_over(self, offer, installer):
        """The warning has been heard. Unless the user pressed Cancel before
        `nothing_left_to_do` took it away, which can be after the checksum
        came back: the file is on disk by then, but the user has been told it
        can be stopped and acting on that cannot turn into an install."""
        if self.frame is None:
            return
        if not self._cancelled:
            self._start_installer(offer, installer)
            return
        checker.log("cancelled after the download, so nothing was installed")
        self.frame.show_state()
        # The verified installer is left where it is, as it is by a cancel
        # during the checksum: the offer still stands, and the next attempt
        # finds the file and skips the download.
        self._write(phrases.CANCELLED_DOWNLOAD)

    def _start_installer(self, offer, installer):
        """Launch the installer, which sees that every Claudio closes for it
        and brings this window back (`selfupdate.installer`)."""
        if self.frame is None:
            return
        # Recorded BEFORE the installer starts, because this process will be
        # gone before it finishes and nothing in it can report the outcome.
        # The next launch reads this and says whether it took.
        settings.APP_UPDATE_INSTALLING.save(f"{offer.version}|{installer}")
        restart.register(self._restart_arguments())

        try:
            update_installer.start(
                installer, self._restart_arguments(),
                os.path.join(paths.logs_dir(), UPDATE_LOG))
        except OSError as exc:
            checker.log(f"could not start {installer}: {exc}")
            settings.APP_UPDATE_INSTALLING.save("")
            restart.unregister()
            self.frame.show_state()
            # Claudio has just promised to close, so the correction cannot
            # wait. The download is still on disk, so there is a way forward:
            # name it.
            self._forget_the_offer()
            sentence = phrases.update_did_not_take(running_version(),
                                                   installer)
            self._write(sentence)
            self._show_failure(sentence)

    def _restart_arguments(self):
        """What this process should be started again with once the installer
        has closed it. A window of the background Claudio comes back as the
        background Claudio, shown only if it was: restarting one of those as
        an ordinary project window would leave the tray icon, the Project
        Launcher and the voice behind.

        A project window with a conversation comes back IN that conversation.
        One with none yet passes no id and opens on the welcome."""
        if self.frame.background:
            return ([autostart.TRAY_ARG, autostart.ASSISTANT_ARG]
                    if self.frame.IsShown() else [autostart.TRAY_ARG])
        arguments = [FOLDER_ARG, self.frame.cwd]
        if self.frame.session_id:
            arguments += [RESUME_ARG, self.frame.session_id]
        return arguments

    # ---- the report from the other side of the restart -------------------

    def launch_report(self):
        """On the first launch after Claudio started an installer that did
        not take, the sentence saying so; otherwise "". An update that did
        take is told by its own dialog instead, once the window has settled
        (`ask_waiting`). Clears the record as it reads it, so one update does
        not report itself on every launch from then on.

        Read before the window says anything, because a failure has to be
        the FIRST thing heard: it is about what the last run did, so it
        belongs before anything this run says. The frame places it, ahead of
        the welcome or of the line its conversation load speaks first; spoken
        on its own, it would race them."""
        record = settings.APP_UPDATE_INSTALLING.get() or ""
        if not record:
            return ""
        settings.APP_UPDATE_INSTALLING.save("")

        wanted_text, _, installer = record.partition("|")
        wanted = UpdateVersion.parse(wanted_text)
        running = running_version()
        if wanted is None or running is None:
            return ""

        if running < wanted:
            # Still on the old version: the installer ran and nothing changed,
            # or it never ran at all. The downloaded file is the way out, so
            # name it.
            checker.log(f"restarted still on {running}, wanted {wanted}")
            return phrases.update_did_not_take(
                running, installer or paths.updates_dir())

        # A skip is forgotten once an update has actually landed: the version
        # that was turned down is behind us, and leaving it stored would
        # swallow nothing but costs a stale line in the settings file.
        settings.APP_UPDATE_SKIPPED.save("")
        checker.log(f"updated to {running}")
        # A screen reader drops events from a background window, so the news
        # is only heard from in front.
        self._surface()
        _discard_downloads()
        self._updated_to = running
        return ""

    def _surface(self):
        """Bring this window back to the front, and ONLY on a launch that
        followed our own installer. `restart.surface` carries the reasoning;
        the scoping is here, because anything wider would be Claudio taking
        the foreground from somebody's work."""
        if not self.frame.IsShown():
            # The background Claudio's window is hidden on purpose: it is the
            # tray icon, the Project Launcher and the voice, not somewhere to
            # put the user.
            return
        restart.surface(self.frame.GetHandle())


def _discard_downloads():
    """Throw away the downloaded installer, on the first launch after an
    update CONFIRMED to have landed and on no other path. Every other one has
    to keep it, because a failed install tells the user to run the file by
    hand. Nobody deleting it at all costs 91 MB per release, for ever."""
    folder = paths.updates_dir()
    shutil.rmtree(folder, ignore_errors=True)
    if os.path.isdir(folder):
        # Setup can still hold the file open seconds after restarting us.
        # Logged rather than retried: the next download replaces it, and the
        # launch after that update clears it.
        checker.log(f"could not remove {folder}")


class _Watcher(downloader.Watcher):
    """The download's view of the dialog. Everything it reports has to cross
    on to the UI thread; the one thing it answers, the cancel, is a flag the
    dialog sets and is read here directly."""

    def __init__(self, updates, dialog):
        self.updates = updates
        self.dialog = dialog
        self._shown = None

    def progress(self, received, total):
        # ONE CALL PER WHOLE PER CENT. A 91 MB download arrives in 91 blocks,
        # and a bar redrawn for a fraction it already shows is work the UI
        # thread does not need.
        if total <= 0:
            # No declared length, so there is no fraction to show: the bar
            # pulses instead, and a pulse needs a call per block.
            wx.CallAfter(self.dialog.progress, received, total)
            return
        percent = received * 100 // total
        if percent != self._shown:
            self._shown = percent
            wx.CallAfter(self.dialog.progress, received, total)

    def checking(self):
        wx.CallAfter(self.updates._checking)

    def cancelled(self):
        return self.dialog.cancelled
