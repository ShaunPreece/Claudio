"""Keeping the user's Claude Code installed and current, from the main window:
the daily background check, Check for Claude Code updates and its window
(`ui.claude_update_dialog`), the update itself, installing Claude Code when it
is missing, and the installation report (`ui.claude_report_dialog`).

A SLOW PROBE SAYS SO WHILE IT RUNS. The check is several probes in series
(`claude --version` up to 15 seconds, `claude doctor` 60, then npm, winget or
Anthropic's release server), so two minutes or more is a normal worst case,
and nothing on screen moves meanwhile. Never promise "a minute": a duration
that is wrong in the slow direction is worse than none, because the user
concludes the app has hung.

THE REPORT IS NOT PART OF THE CHECK. It is for somebody helping when Claude
Code will not update, so the update window offers it as Details only when a
check or an update fails, and the Claude menu has it on its own. What the
updater printed goes to `claude_update.log`, never on screen: it can claim the
opposite of what happened.
"""

import os
import threading
import time

import wx

import peers
import settings
import updater
from applog import log
from spoken import count_of
from system_names import COMPUTER
from ui import claude_health, claude_install, sign_in
from ui.claude_report_dialog import show_report
from ui.claude_update_dialog import ClaudeUpdateDialog
from ui.spoken_steps import STILL_EVERY_SECONDS, SpokenSteps, still_line
from ui.worker import run_off_ui


# The Claude menu's item, named here so every message that tells the user to
# choose it cannot drift from the label. It says Claude Code because Claudio
# has an update check of its own: two items called "Check for updates" are
# indistinguishable read aloud, and it is Claude Code's version that this one
# moves, not Claudio's and not the model.
CHECK_ITEM = "Check for Claude Code updates"
# C, not U: the Claude menu already has Account and &usage.
CHECK_ITEM_MENU = "&Check for Claude Code updates"
REPORT_ITEM_MENU = "Claude Code &installation report..."

_GETTING_READY = "Getting ready to update Claude Code."

LOG_NAME = "claude_update"

# Said for anything that would start another Claude while one is paused.
PAUSED_FOR_UPDATE = ("Claude is being updated. Try again when the update has "
                     "finished.")

NOT_INSTALLED = (
    "Claude Code is not installed, so this window can't start a "
    "conversation yet. When you are ready, open the Claude menu and "
    f"choose {CHECK_ITEM} to install it.")


class ClaudeUpdates:
    def __init__(self, frame):
        self.frame = frame
        # Gates every update and install action, so two can never overlap.
        self.updating = False
        self._checking = False
        self._check_started = 0.0
        # The pending "still ..." line, and what it says is still going on.
        self._reassurer = None
        self._doing = "checking"
        # Claude stopped for an update, here or in another window, and what
        # restarting it needs. restart_engine refuses while paused: a new
        # claude.exe would lock the file the update is replacing.
        self.paused = False
        self._paused_by_peer = False
        self._resume_id = None
        self._had_engine = False
        # The update window while it is up, and what it says, a line at a
        # time.
        self.dialog = None
        self._spoken = SpokenSteps(lambda: self.dialog)
        # What the open window's check found: the installed version and the
        # UpdateCheck, passed to the report so it does not probe them again.
        self._found = (None, None)
        # Claude Code is missing, so Install installs it rather than updating.
        self._missing = False
        self._install_chosen = False
        # The version on offer, or None for an update run without one known.
        self._offered = None

    def close(self):
        """Called as the window closes, to stop the "still checking" line,
        which runs on a timer and speaks through the frame."""
        self._checking = False
        if self._reassurer is not None:
            self._reassurer.Stop()
            self._reassurer = None

    # ---- the daily background check --------------------------------------

    def maybe_auto_check(self):
        """At most once a day, ask whichever installer manages Claude Code
        whether a newer version exists, and speak only if one definitely does.
        No modal, no focus change, no token cost."""
        if not self.frame.engine:
            return
        if time.time() - settings.CLAUDE_LAST_UPDATE_CHECK.get() < 24 * 3600:
            return

        def work():
            try:
                current = updater.installed_version()
                return current, updater.check_for_update(
                    updater.doctor_summary(), current)
            finally:
                # Saved even after a failed probe: backing off a day beats
                # retrying on every launch, and the menu can always force it.
                settings.CLAUDE_LAST_UPDATE_CHECK.save(time.time())

        def done(found):
            current, check = found
            if current and check.status == updater.AVAILABLE:
                self._announce_available(current, check.version)

        # Nothing waits on a check nobody asked for, so a failure is only
        # recorded.
        run_off_ui(work, done, owner=self.frame, name="claude-update-check")

    def _announce_available(self, current, available):
        if self.updating:
            return
        self.frame.notify(
            f"A Claude update is available. Installed {current}, latest "
            f"{available}. To install it, choose {CHECK_ITEM} from the "
            "Claude menu."
        )

    # ---- the update check ------------------------------------------------

    def on_check(self, _event=None):
        """The Claude menu item. DEFERRED OUT OF THE EVENT: a menu item's
        handler runs inside Windows' teardown of menu mode, so a window opened
        from there arrives behind the menu closing and focus coming back."""
        wx.CallAfter(self._check_now)

    def _check_now(self):
        """The update window, from the check until it is closed."""
        if self.updating or self.dialog is not None:
            return
        self._found = (None, None)
        self._missing = self._install_chosen = False
        self._offered = None
        self.dialog = ClaudeUpdateDialog(self.frame, self._install_pressed,
                                         self.show_details, self._say_still)
        self._start_reassuring("checking")

        def work():
            # Each probe once: `claude doctor` alone takes about a second.
            current = updater.installed_version()
            doctor = updater.doctor_summary()
            return (current, updater.detect_install_method(doctor),
                    updater.check_for_update(doctor, current))

        def failed(_exc):
            # Not _show_answer: that reads a missing version as "not
            # installed" and offers an install, when all that is known is
            # that the check itself fell over.
            self._checking = False
            self._show_unknown(None)

        # The window is the owner: a check answering after it has closed
        # changes nothing.
        run_off_ui(work, lambda found: self._show_answer(*found), failed,
                   owner=self.dialog, name="claude-update-check-asked")
        try:
            self.dialog.ShowModal()
        finally:
            self._checking = False
            self._spoken.close()
            self.dialog.Destroy()
            self.dialog = None
        if self._install_chosen:
            self._install()
            return
        if self._missing:
            self.frame.notify(NOT_INSTALLED, "Not installed")
        self.frame.transcript.focus_input()

    def _start_reassuring(self, doing):
        """Say periodically that a slow probe is still running. ONE CHAIN AT
        A TIME: a probe can end and another start inside one interval, so the
        pending line is replaced rather than left to carry on beside a new
        one."""
        self._check_started = time.monotonic()
        self._checking = True
        self._doing = doing
        if self._reassurer is not None:
            self._reassurer.Stop()
        self._reassurer = wx.CallLater(STILL_EVERY_SECONDS * 1000,
                                       self._reassure)

    def _reassure(self):
        # SPOKEN ONLY, never `notify`, and never the status bar alone, which
        # is not spoken. This repeats for as long as a slow probe runs, and a
        # written line per tick is exactly the progress noise the app exists
        # to remove. The outcome that follows is what gets written down.
        if not self._checking or self.dialog is None:
            self._reassurer = None
            return
        self._say_still()
        self._reassurer = wx.CallLater(STILL_EVERY_SECONDS * 1000,
                                       self._reassure)

    def _say_still(self):
        """Also Please wait's answer, while the update runs."""
        self._spoken.say(still_line(self._doing, self._check_started))

    def _present(self, show, sentence):
        """Move the window to its next view, then say what it now says."""
        self._spoken.change(show)
        self._spoken.say(sentence)

    def _show_answer(self, current, method, check):
        self._checking = False
        self._found = (current, check)
        if not current:
            self._missing = True
            text = (
                f"Claude Code is not installed on this {COMPUTER}. Claudio is "
                "a front-end for Claude Code and needs it to run. Install it "
                "now? It downloads directly from Anthropic, needs no other "
                "software, and can take a few minutes.")
            self._present(lambda d: d.offer("Claude Code is not installed",
                                            text, "&Install Claude Code"),
                          text)
            return
        if check.status == updater.UNKNOWN:
            self._show_unknown(current)
            return
        if check.status != updater.AVAILABLE:
            text = f"Claude Code is up to date, version {current}."
            self._present(lambda d: d.answer("Claude Code is up to date",
                                             text), text)
            return
        self._offered = check.version
        if method in updater.LOCKED_WHILE_RUNNING:
            effect = ("Installing it pauses Claude in every Claudio window, "
                      "and each conversation carries on when it finishes.")
        else:
            effect = ("Your conversations carry on while it installs, and "
                      "the new version is used the next time Claude starts.")
        text = (f"Claude Code {check.version} is available. You have "
                f"{current}. {effect}")
        self._present(lambda d: d.offer(
            f"Claude Code {check.version} is available", text, "&Install"),
            text)

    def _show_unknown(self, current):
        """The check produced no answer. Say so, never "up to date", and offer
        to update anyway: the updater is the same tool and will explain
        properly if it cannot run."""
        version = f" Installed version {current}." if current else ""
        text = (
            "Claudio could not find out whether a Claude Code update is "
            f"available.{version} This usually means the check timed out, or "
            "the tool that installed Claude Code is not available on this "
            f"{COMPUTER}. It does NOT mean you are up to date. Update anyway "
            "runs the update regardless, and Details shows how Claude Code is "
            "installed.")
        self._present(lambda d: d.offer(
            "Could not check for Claude Code updates", text, "&Update anyway",
            details=True), text)

    def _install_pressed(self):
        if self._missing:
            # Claude Code's installer has a window of its own, so this one
            # closes first (`on_check`).
            self._install_chosen = True
            self.dialog.EndModal(wx.ID_OK)
            return
        self.start_update()

    # ---- the installation report -----------------------------------------

    def on_report(self, _event=None):
        """The Claude menu item, deferred as `on_check` is."""
        wx.CallAfter(self.show_report, self.frame)

    def show_details(self):
        """Details in the update window: the installation report."""
        current, check = self._found
        self.show_report(self.dialog, current, check)

    def show_report(self, parent, version=None, check=None):
        show_report(parent, version, check)

    # ---- the update --------------------------------------------------------

    def start_update(self):
        """Probe off the GUI thread, then decide and run the update on it.

        THE PROBES TAKE SECONDS: install-method detection about a second the
        first time, a status round trip to each other window (up to 3 seconds
        for one that hangs) and a process snapshot. On the GUI thread the
        window is frozen and silent for all of it."""
        if self.updating or self.dialog is None:
            return
        # Set now, so a second request during the probe is refused.
        self.updating = True
        self._start_reassuring("updating")
        self._present(lambda d: d.start_running(_GETTING_READY),
                      _GETTING_READY)

        def probe():
            # The native updater's renamed claude.exe.old.<timestamp> is its
            # one rollback copy: never clean it up.
            needs_unlock = (updater.detect_install_method()
                            in updater.LOCKED_WHILE_RUNNING)
            answers, others = [], 0
            if needs_unlock:
                answers = [a for a in (peers.status(pid) for pid in peers.find())
                           if a]
                others = updater.other_claude_count(
                    [os.getpid(), *(a["pid"] for a in answers)])
            return needs_unlock, answers, others

        run_off_ui(probe, lambda found: self._run_update(*found),
                   lambda exc: self._not_run(
                       "Update not run",
                       f"Claude Code could not be updated: {exc}"),
                   owner=self.frame, name="update-probe")

    def _not_run(self, title, sentence):
        """The update stopped before anything was changed. Close is announced
        first, so the reason is the last thing heard."""
        self.updating = False
        self._checking = False
        self.frame.show_state()
        self._present(lambda d: d.finish(title, sentence), sentence)

    def _run_update(self, needs_unlock, answers, others):
        windows = []
        if needs_unlock:
            windows = self._windows_to_pause(answers, others)
            if windows is None:
                return
        # Captured before shutdown, so the worker waits for exactly these.
        # They include the claude.exe of any other window in this process,
        # which is why those pause too: waited on while still running, they
        # would be terminated as stragglers.
        own_pids, tasks_ended = (self._pause_engine() if needs_unlock
                                 else ([], ""))
        if tasks_ended:
            # Kept after the update window, which says it too, has closed.
            self.frame.append("System", tasks_ended)
        siblings = []
        if needs_unlock:
            siblings = [h for h in self._siblings() if h.pause_as_sibling()]
        offered = self._offered

        def work():
            held = []
            try:
                pids = list(own_pids)
                for pid in windows:
                    conn, reply = peers.pause(pid)
                    if conn is None:
                        return False, "Update not run", (
                            "Another Claudio window did not pause its Claude "
                            "session, so the update was not run and nothing "
                            f"was changed. Close that window, then choose "
                            f"{CHECK_ITEM} again."
                        )
                    held.append(conn)
                    pids += reply.get("pids") or []
                # Verify every claude.exe has exited, and terminate a
                # straggler: a fixed sleep races the shutdown and leaves the
                # file locked.
                if pids:
                    still = updater.wait_for_pids_exit(pids, timeout=10.0)
                    if still:
                        updater.terminate_pids(still)
                        updater.wait_for_pids_exit(still, timeout=5.0)
                elif needs_unlock:
                    # Process enumeration failed: a grace period instead.
                    time.sleep(1.5)
                # The updaters exit 0 whether or not they installed anything,
                # so comparing versions is the only thing that knows.
                before = updater.installed_version()
                ok, output = updater.update()
                updater.forget_detection()
                after = updater.installed_version()
                outcome = _outcome_text(ok, output, before, after,
                                        interrupted=needs_unlock,
                                        offered=offered)
                log(f"update from {before} (offered {offered}) to {after}: "
                    f"{outcome[1]}. The updater "
                    f"{'succeeded' if ok else 'failed'} and printed:\n"
                    f"{(output or '').strip() or '(nothing)'}", name=LOG_NAME)
                return outcome
            finally:
                # The other windows restart now; this one once its result is
                # in.
                for conn in held:
                    peers.resume(conn)

        def done(outcome):
            self._update_done(outcome, needs_unlock, siblings)

        if needs_unlock:
            running = (
                "Installing the Claude update now. This can take a few "
                "minutes. Claude is paused in every Claudio window, and each "
                "conversation carries on when the update finishes."
            )
            if tasks_ended:
                running += " " + tasks_ended
        elif self._offered:
            running = (
                f"Installing Claude Code {self._offered}. This can take a few "
                "minutes. Your conversation is not affected."
            )
        else:
            running = (
                "Checking for a Claude Code update, and installing one if there "
                "is one. This can take a few minutes. Your conversation is not "
                "affected."
            )
        self._present(lambda d: d.show_running(running), running)
        # No owner: `_update_done` also resumes the paused sibling windows,
        # which must happen even if this window has gone.
        run_off_ui(work, done,
                   lambda exc: done((False, "Claude Code update failed",
                                     f"The update could not be run: {exc}")),
                   name="claude-update")

    def _update_done(self, outcome, needs_unlock, siblings):
        ok, title, message = outcome
        # try/finally: `updating` gates every later check, and a throw here
        # would disable the update check for the rest of the session.
        try:
            self._checking = False
            self.frame.show_state()
            if needs_unlock:
                self._resume_engine()
        finally:
            for sibling in siblings:
                sibling.end_sibling_pause()
            self.updating = False
        # The window's copy goes when it closes; this one can be read back.
        # Behind the modal it is written, not heard.
        self.frame.notify(message)
        self._present(lambda d: d.finish(title, message, details=not ok),
                      message)
        # The update can leave a copy that no longer answers, or show that
        # it went to a different copy from the one in use. The answer waits
        # for the update window to close.
        claude_health.check(self.frame, claude_health.AFTER_UPDATE)

    def _windows_to_pause(self, answers, others):
        """The other Claudio windows to pause for the update, or None when it
        cannot go ahead, the window having said why. `answers` is each other
        window's `peers.status`, and `others` the claude.exe processes outside
        every window, both probed off the GUI thread."""
        if (any(a.get("updating") for a in answers)
                or any(h.updating for h in self._siblings())):
            self._not_run(
                "Update already running",
                "Another Claudio window is already updating Claude. Wait for "
                f"it to finish, then choose {CHECK_ITEM} again if you "
                "still need to.")
            return None

        pids = [a["pid"] for a in answers]
        # Every claude.exe outside those windows locks the file too, and only
        # its own user can close it.
        if others:
            what = (f"{count_of(others, 'Claude process', 'Claude processes')} "
                    f"that Claudio cannot pause {'is' if others == 1 else 'are'}")
            self._not_run(
                "Close other Claude sessions first",
                f"{what} running, and Windows will not let the update replace "
                "files that are in use. This is usually 'claude' running in a "
                "terminal, or a Claudio window that is not responding. Close "
                f"it, then choose {CHECK_ITEM} again.")
            return None

        busy = [a.get("title") or "Claudio" for a in answers if a.get("busy")]
        if busy:
            dlg = wx.MessageDialog(
                self.dialog,
                "Claude is still working in "
                + ("another Claudio window" if len(busy) == 1
                   else f"{len(busy)} other Claudio windows")
                + ": " + "; ".join(busy) + ".\n\n"
                "Updating stops that reply part way. The conversation is kept "
                "and carries on after the update.",
                "Claude is still working",
                wx.YES_NO | wx.NO_DEFAULT | wx.ICON_QUESTION,
            )
            dlg.SetYesNoLabels("&Update now", "&Not now")
            try:
                go = dlg.ShowModal() == wx.ID_YES
            finally:
                dlg.Destroy()
            if not go:
                self.updating = False
                self._checking = False
                self.frame.show_state()
                self.dialog.back_to_offer()
                return None
        return pids

    # ---- pausing for an update -------------------------------------------
    #
    # The window running the update pauses itself, and asks every other
    # Claudio window to pause through peers.py. A paused window keeps its
    # transcript and resumes the same conversation; anything typed meanwhile
    # queues and is sent once Claude is ready.

    def _pause_engine(self):
        """Stop this window's Claude so its claude.exe can be replaced.
        Returns the claude.exe pids to wait for, captured before the shutdown
        so they are exactly this window's, and a sentence on the background
        tasks that ended with it, or ""."""
        frame = self.frame
        pids = updater.own_claude_pids(os.getpid())
        running = sum(task.running for task in frame.tasks.background())
        tasks_ended = (
            f"{count_of(running, 'background task')} "
            f"{'was' if running == 1 else 'were'} stopped for the update."
            if running else "")
        self.paused = True
        self._resume_id = frame.session_id
        self._had_engine = frame.engine is not None
        if frame.engine:
            frame.remote.on_engine_paused()
            frame.drop_engine()
        return pids, tasks_ended

    def _resume_engine(self, notice=None):
        if not self.paused:
            return
        self.paused = False
        frame = self.frame
        if notice:
            frame.notify(notice)
        if self._had_engine:
            # The transcript is untouched, so nothing reloads.
            frame.build_engine(resume=self._resume_id)
            frame.set_status("Starting Claude...")

    def peer_status(self):
        """For peers.serve, on its thread."""
        frame = self.frame
        answer = _on_gui(lambda: {
            "pid": os.getpid(),
            "title": frame.GetTitle(),
            "busy": bool(frame.engine and frame.engine.is_busy()),
            "updating": self.updating,
        }, peers.STATUS_TIMEOUT - 1)
        return answer or {}

    def peer_pause(self):
        """For peers.serve, on its thread."""
        reply = _on_gui(self._pause_for_peer, peers.PAUSE_TIMEOUT - 3)
        if reply is None:
            # Too late: the updating window has given up on this one. Queued
            # behind the pause, so it undoes it if the pause runs after all.
            wx.CallAfter(self._end_peer_pause, "Claude is starting again.")
            return {"paused": False}
        return reply

    def peer_resume(self):
        """For peers.serve, on its thread."""
        wx.CallAfter(self._end_peer_pause,
                     "The Claude update has finished. Claude is starting again.")

    def _siblings(self):
        """The other windows in this process: the background Claudio holds
        two, and `peers.find` lists other processes only."""
        return [h for h in peers.local_handlers() if h is not self]

    def pause_as_sibling(self):
        """On the GUI thread, for an update started in another window of this
        process. True if this window's Claude was stopped."""
        return bool(self._pause_for_peer().get("paused"))

    def end_sibling_pause(self):
        self._end_peer_pause(
            "The Claude update has finished. Claude is starting again.")

    def _pause_for_peer(self):
        if self.updating:
            return {"paused": False}
        # Gates this window's own update actions until the resume.
        self.updating = True
        self._paused_by_peer = True
        pids, tasks_ended = self._pause_engine()
        self.frame.set_status("Paused for a Claude update")
        notice = (
            "Claude is paused while another Claudio window installs a Claude "
            "update. This conversation carries on when the update finishes, "
            "and anything you type meanwhile is sent then.")
        self.frame.notify(f"{notice} {tasks_ended}" if tasks_ended else notice)
        return {"paused": True, "pids": pids}

    def _end_peer_pause(self, notice):
        if not self._paused_by_peer:
            return
        self._paused_by_peer = False
        self.updating = False
        self._resume_engine(notice)

    # ---- installing when missing -----------------------------------------

    def _install(self):
        """Anthropic's installer, chosen in the update window. At startup,
        installing is setup's (`welcome_window`)."""
        if self.updating:
            return
        self.updating = True
        frame = self.frame
        try:
            outcome = claude_install.install(
                frame, "Press Continue to start Claude.",
                "The conversation has the command to install it yourself.")
        finally:
            self.updating = False
        if not (outcome.installed or outcome.restart):
            # Written, not spoken: the window has just said where it is, and
            # Copy code reaches the command from here.
            frame.append("Install failed",
                         claude_install.failure_text(outcome.details))
        frame.transcript.focus_input()
        if outcome.restart:
            # Lasting, and said nowhere else once the install window closes.
            frame.set_status("Restart required")
        if outcome.installed:
            frame.start_claude()
            # Does nothing while setup is still owed a step (sign-in skipped
            # because the install had failed), which the next launch offers.
            sign_in.start_background()


def _outcome_text(ok, output, before, after, interrupted, offered=None):
    """The update's (ok, title, message): the message is the window's text
    and is said. `offered` is the version the check found, None after Update
    anyway. Runs on the worker thread, so it must not touch the GUI."""
    unchanged = bool(ok and before and after and before == after)
    if unchanged and offered and offered != before:
        # `claude update` prints "Successfully updated" and exits 0 when the
        # new version downloaded but claude.exe could not be replaced, so an
        # offered version that did not arrive is a failure, never "up to date".
        return _failed(
            f"Version {before} is still installed, not {offered}. Something "
            "was still using Claude's file. Close any 'claude' running in a "
            "terminal, and any Claudio window that is not responding, then "
            "try again.")
    if unchanged:
        return True, "Claude Code is up to date", (
            f"Claude Code is already up to date, version {after}. Nothing was "
            "changed."
        )
    if ok:
        changed = (
            f"Claude Code updated from {before} to {after}."
            if before and after else
            f"Claude Code is now version {after or 'unknown'}."
        )
        if interrupted:
            return True, "Claude Code updated", (
                f"{changed} Your conversation has been restored, so you can "
                "carry on where you left off."
            )
        # A native update takes effect on the next launch: the claude.exe
        # answering this conversation keeps its loaded image.
        return True, "Claude Code updated", (
            f"{changed} This conversation carries on with the previous "
            "version. The new one is used the next time you start Claudio."
        )
    if updater.is_access_denied(output):
        reason = (
            "Claude could not be replaced because a Claude process was still "
            "using the file. Close any 'claude' running in a terminal, and "
            "any Claudio window that is not responding, then try again."
        )
    else:
        reason = (
            "If another Claude session is open (including a terminal), "
            "close it and try again."
        )
    return _failed(reason)


def _failed(reason):
    return (False, "Claude Code update failed",
            f"The update did not complete. {reason}")


def _on_gui(fn, timeout):
    """Run fn on the GUI thread and return its result, or None if it raised
    or did not finish within timeout seconds."""
    done = threading.Event()
    result = []

    def run():
        try:
            result.append(fn())
        finally:
            done.set()

    wx.CallAfter(run)
    return result[0] if done.wait(timeout) and result else None
