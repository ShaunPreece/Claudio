"""Remote Control hosted in this window's own session, so the Claude phone app or
claude.ai/code can carry on the conversation while it stays here. Both ends
see every turn; a prompt from either opens an ordinary turn in this window.

Approvals for a remote turn reach the phone as well as this window. Whichever
answers first wins, and the CLI withdraws the other (see
MainFrame._permission_handler).

Hosting belongs to the engine, but the remote session the phone lists does
not have to: the CLI archives that session when its process ends, and the
next engine in the same folder reattaches to it by its bridge id, which
unarchives it (`Engine.set_remote_control`). A new conversation, a resume, a rewind or an update therefore keeps
the phone where it was. Changing folder, or switching it off from the menu,
lets the bridge id go, so the next switch-on is a new remote session.

Remote Control works on every subscription plan (on Team and Enterprise only
once an owner enables it) and needs a claude.ai login; an API key cannot host
it. The CLI's refusal is passed on in its own words.
"""

import os
import threading

import wx

import peers
import remote_names
import settings
from paths import same_folder
from system_names import COMPUTER
from ui.clipboard import copy_to_clipboard
from ui.text_dialog import TextDialog
from ui.worker import when_answered


ENDED_NOTICE = ("Remote Control was switched off when the folder changed. "
                "Turn it on again from the Sessions menu to reach this "
                "conversation.")
# A reattached remote session keeps its history on the service, so the phone
# shows the earlier messages above this conversation, rewound ones included.
# Never promise the phone matches the window.
CARRIED_NOTICE = ("Remote Control is still on. On your phone, this "
                  "conversation continues in the same entry, after the "
                  "earlier messages.")

# Shown once, the first time the user switches hosting on themselves, then
# never again. A dialog every time would be in the way: this is a
# per-conversation switch flipped whenever the user leaves the desk, which is
# why it stays a check item rather than becoming a dialog of its own like the
# Tools menu's sign-in switches. `settings.REMOTE_CONTROL_EXPLAINED` records it.
EXPLAIN_TITLE = "Remote Control"
EXPLAIN_HEADING = "Remote Control is on for this conversation."
EXPLAIN_ABOUT = (
    "This conversation now appears in the Claude app on your phone, and at "
    "claude.ai/code, under Code as Claudio and the folder name. You can carry "
    "on from either place: a message sent from the phone appears here as it "
    "arrives, and every reply appears in both.\n\n"
    "When Claude asks permission to do something, the question reaches your "
    "phone as well as this window. Answer it in whichever you have to hand "
    "and the other one withdraws it.\n\n"
    "Remote Control stays on when you start a new conversation or resume an "
    "old one, and the phone carries on in the same entry, after the earlier "
    "messages. Changing folder ends it, and you switch it on again from the "
    "Sessions menu. Closing the window ends it too, and the Claude app stops "
    "listing it.\n\n"
    f"This {COMPUTER} must stay awake for any of it, though a locked screen is fine."
)
EXPLAIN_COPIED = "\n\nThe link to this session is on the clipboard."
EXPLAIN_ONCE = (
    "\n\nYou are seeing this because it is the first time. It will not appear "
    "again: Remote Control is on the Sessions menu, and the window title says "
    "when it is on."
)

# How long a window waits on its own Claude to switch Remote Control on for
# another window. Inside the asker's own wait, so the answer reaches it.
PEER_WAIT = peers.REMOTE_TIMEOUT - 5


class RemoteControl:
    def __init__(self, frame, auto=False, launcher=False):
        self.frame = frame
        self._active = False
        self.url = None
        # Set when a replaced engine took hosting with it; cleared once spoken.
        self.ended_notice = ""
        # The CLI's refusal of the last switch-on, or None once one succeeds,
        # for the launcher's status dialog.
        self.problem = None
        # Switch on whenever a session becomes ready, including the one a new
        # conversation brings: for the launcher and for a window opened from
        # the phone. Turning it off from the menu ends that.
        self.auto = auto
        self.launcher = launcher
        # The launcher's opening list is due once hosting is on, once per
        # conversation: a session resumed after an update pause already has
        # it. See `on_answer`.
        self._greet = False
        self._greeted = False
        # Hosting was on when an update paused the engine, so the session
        # that replaces it asks again once, automatic window or not.
        self._restore = False
        # Set only by a switch-on the user chose from the menu, so the
        # first-time explanation cannot open on the launcher's hidden window
        # at sign-in, or on a window another window asked to host.
        self._explain = False
        # Requests from another window (`peer_turn_on`) waiting for the
        # engine's answer, as (event, answer dict) pairs.
        self._peer_waiters = []
        # The remote session the phone lists, kept while the next engine in
        # this folder should reattach to it. See the note at the top.
        self._bridge_id = None
        # Hosting was on when a new conversation replaced the engine, so the
        # next session asks again.
        self._carry = False
        # The request in flight reattaches; and it carries hosting over from
        # the engine before, which is answered more briefly.
        self._reattaching = False
        self._carried = False
        # The engine's answer still to come. One from an engine since
        # replaced is not for this window any more (`_answered`).
        self._pending = None

    @property
    def active(self):
        """Hosting, as last confirmed by the engine. A request in flight
        leaves it unchanged until answered."""
        return self._active

    @active.setter
    def active(self, value):
        value = bool(value)
        if value != self._active:
            self._active = value
            # The window title carries the state, which is why nothing sets
            # `_active` directly.
            self.frame.refresh_title()

    def on_menu(self, _event=None):
        frame = self.frame
        if not frame.engine:
            frame.notify("Remote Control needs Claude to be running in this "
                         "window first.", "Remote Control")
            return
        if self.active:
            self.auto = False
            # Switched off on purpose, so the next switch-on is a new remote
            # session rather than this one coming back.
            self._bridge_id = None
        else:
            self._explain = not settings.REMOTE_CONTROL_EXPLAINED.get()
        self._request(not self.active)

    def on_ready(self):
        """A session is ready. Hosting does not survive an engine, so an
        automatic window asks again for every one, and so does a window that
        had it on when the engine was replaced or paused."""
        self._greet = self.launcher and not self._greeted
        if (self.auto or self._restore or self._carry) and not self.active:
            self._carried = self._carry or self._restore
            self._restore = self._carry = False
            self._request(True)

    def _request(self, enable):
        frame = self.frame
        frame.set_status("Turning Remote Control on..." if enable
                         else "Turning Remote Control off...")
        reattach = self._bridge_id if enable else None
        self._reattaching = bool(reattach)
        request = frame.engine.set_remote_control(enable, self.listed_name,
                                                  reattach=reattach)
        self._pending = request
        when_answered(request,
                      lambda answer: self._answered(request, answer, None),
                      lambda exc: self._answered(request, {}, str(exc)),
                      owner=frame)

    def _answered(self, request, answer, error):
        # A replaced engine's shutdown fails its requests with "Claude has
        # stopped", which is no refusal of the next engine's hosting.
        if request is not self._pending:
            return
        self._pending = None
        self.on_answer(answer, error)

    def _drop_request(self):
        """Forget the request in flight, with what was to follow its
        answer: the engine that would answer it is gone."""
        self._pending = None
        self._reattaching = self._carried = self._explain = False

    @property
    def listed_name(self):
        """The name the phone's Code list shows this window under."""
        if self.launcher:
            return remote_names.launcher_name()
        cwd = self.frame.cwd
        return remote_names.project_name(
            os.path.basename(os.path.normpath(cwd)) or cwd)

    # ---- asked by another window -----------------------------------------

    def peer_turn_on(self, folder):
        """For peers.host_remote, on its thread: the Project Launcher was asked
        to open this window's project, which a second window cannot do, so
        hosting is switched on here instead and the phone carries on this
        conversation. None if `folder` is not this window's."""
        if not same_folder(folder, self.frame.cwd):
            return None
        waiter = (threading.Event(), {})
        wx.CallAfter(self._turn_on_for_peer, waiter)
        if not waiter[0].wait(PEER_WAIT):
            return {"on": False, "reason": "Claude did not answer in time."}
        return waiter[1]

    def _turn_on_for_peer(self, waiter):
        frame = self.frame
        if frame.updates.paused:
            _settle(waiter, {"on": False,
                             "reason": "Claude is being updated there."})
        elif not frame.engine:
            _settle(waiter, {"on": False,
                             "reason": "Claude is not running there."})
        elif self.active:
            _settle(waiter, {"on": True, "name": self.listed_name})
        else:
            self._peer_waiters.append(waiter)
            self._request(True)

    def _answer_peers(self, answer):
        waiters, self._peer_waiters = self._peer_waiters, []
        for waiter in waiters:
            _settle(waiter, answer)

    def on_answer(self, answer, error=None):
        """The engine's answer to `_request`: its {"enabled", "url",
        "bridge_id"}, or the CLI's refusal as `error`."""
        frame = self.frame
        reattached, self._reattaching = self._reattaching, False
        if error and reattached:
            # The remote session has gone (deleted, or expired on the
            # service; an archived one is unarchived by the reattach), so
            # ask once for a new one.
            self._bridge_id = None
            self._request(True)
            return
        carried, self._carried = self._carried, False
        explain, self._explain = self._explain, False
        if error:
            self.active = False
            self.url = None
            self.problem = error
            self._answer_peers({"on": False, "reason": f"Claude said: {error}"})
            frame.set_status("Remote Control is off")
            frame.alert(
                f"Could not turn Remote Control on. Claude said: {error}",
                "Remote Control")
            return
        self.problem = None
        self.active = bool(answer.get("enabled"))
        self.url = answer.get("url") if self.active else None
        if self.active:
            self._bridge_id = answer.get("bridge_id") or self._bridge_id
        if self._peer_waiters:
            self._answer_peers(
                {"on": True, "name": self.listed_name} if self.active
                else {"on": False, "reason": "Claude switched it off."})
        if not self.active:
            frame.set_status("Remote Control is off")
            frame.notify("Remote Control is off. This conversation is no "
                         "longer reachable from your phone.", "Remote Control")
            return
        frame.set_status("Remote Control is on")
        if self._greet:
            # A conversation opened on the phone shows only what has been
            # said, and the CLI has no way to post a message without a turn,
            # so the launcher asks for its own list. Sent once hosting is on,
            # so the phone has it whenever it joins.
            self._greet = False
            self._greeted = True
            frame.send_launcher_opening()
        if carried:
            # The user has had the link once already, so the clipboard is
            # left alone. An automatic window is carried only across an
            # update pause: `on_engine_replaced` never carries one.
            frame.notify(CARRIED_NOTICE, "Remote Control")
            return
        copied = bool(self.url) and copy_to_clipboard(self.url)
        if explain:
            # Instead of the notice, not as well as it: the dialog is read on
            # open, and the window raises no speech while a modal covers it.
            settings.REMOTE_CONTROL_EXPLAINED.save(True)
            explain_hosting(frame, copied)
            return
        frame.notify(
            "Remote Control is on. In the Claude app on your phone, or at "
            "claude.ai/code, this conversation is listed under Code. Messages "
            "from there appear here as they arrive, and approvals can be "
            "answered in either place."
            + (" The session link is copied to the clipboard." if copied else ""),
            "Remote Control",
        )

    def on_bridge_state(self, state):
        """A system bridge_state message: "ready" and "connected" follow a
        successful start. Anything else means the link to the phone has
        changed, which is worth hearing while somebody is relying on it."""
        if state in ("ready", "connected") or not self.active:
            return
        self.frame.alert(f"Remote Control connection: {state}.",
                         "Remote Control")

    def on_engine_replaced(self, same_folder=True):
        """Hosting belongs to the engine, so the next one in the same folder
        asks again (`on_ready`) and a folder change ends it. The notice is
        left in ended_notice for the caller to speak with its own
        announcement: a separate one would be raised with the welcome or the
        loading message, and a screen reader can drop one of two lines raised
        together."""
        # An automatic window switches it straight back on, so there is
        # nothing to warn about.
        ending = self.active and not same_folder and not self.auto
        self.ended_notice = ENDED_NOTICE if ending else ""
        self._carry = self.active and same_folder and not self.auto
        if not same_folder:
            self._bridge_id = None
        self._drop_request()
        self._answer_peers({"on": False,
                            "reason": "That window started a new conversation."})
        self.active = False
        self.url = None
        self._restore = False
        self._greeted = False

    def on_engine_paused(self):
        """An update has stopped the engine to replace claude.exe and will
        resume the same conversation, so hosting is asked for again rather
        than reported as ended."""
        self._restore = self.active
        self._drop_request()
        self._answer_peers({"on": False,
                            "reason": "Claude is being updated there."})
        self.active = False
        self.url = None


def explain_dialog(parent, copied):
    """The one-time explanation. Built apart from showing it so a test can
    build it: a layout assertion in a dialog that is only ever opened from an
    event handler is swallowed, and shows up as a dialog that never appears."""
    about = EXPLAIN_ABOUT + (EXPLAIN_COPIED if copied else "") + EXPLAIN_ONCE
    return TextDialog(parent, EXPLAIN_TITLE, EXPLAIN_HEADING,
                      "&About Remote Control:", about, (520, 360))


def explain_hosting(parent, copied):
    """Show it, the first time the user switches hosting on. Modal: it
    follows a menu choice they have just made."""
    dialog = explain_dialog(parent, copied)
    try:
        dialog.ShowModal()
    finally:
        dialog.Destroy()


def _settle(waiter, answer):
    event, box = waiter
    box.update(answer)
    event.set()


