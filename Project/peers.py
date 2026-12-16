"""Claudio windows asking one another to pause their Claude sessions, so an
update that replaces claude.exe in place (winget, npm) can run while several
windows, the Project Launcher among them, are open. Each window is a separate
process with its own claude.exe, and Windows will not replace a file any of
them has open.

Every process listens on an address carrying its pid (a named pipe on
Windows, a Unix socket on a Mac), and the addresses are found by listing them,
so there is no registry to go stale.

A peer's pid is always its own `os.getpid()`, never one its launcher saw: a
venv's python.exe is a launcher that runs the real interpreter as a child, so
the pid Popen returns is not the process that owns the claude.exe.

Messages are JSON bytes, never Connection.send/recv: those unpickle whatever
arrives, and anything able to open the pipe could run code through them.

ONE PIPE PER PROCESS, NOT PER WINDOW. The background Claudio holds two windows,
the Project Launcher and the assistant, and a second listener on the same pid's
pipe name would fail. Each window registers its handler with
`serve`, and the process answers for all of them together.

The same pipe carries `reconfigure`, which tells a running background Claudio
that its switches have changed in App settings, `prompt`, which hands words
spoken to the background's voice to the Claudio window that was in front,
`lock`, which tells a window the listen lock is talking to it and hearing
speech for it, `assistant`, which asks the background for its assistant
window, `remote`, which asks the window on a folder to switch Remote
Control on, for a project opened from the phone that is already open on the
PC, `kind`, which asks whether a process is the background Claudio, and
`drive`, which tells the background a Self Drive has started or ended in a
window, so the voice key sends that window its words whatever is in front.

A PAUSE HOLDS ITS CONNECTION OPEN until the resume. The paused window resumes
on the resume message OR on the connection breaking, so an updating window
that crashes part way cannot leave the others paused for good.

`WindowWatch` answers the other question the pipe names can: whether any
Claudio window is open at all, which is what voice input runs for.
"""

import json
import os
import queue
import sys
import threading
import traceback
from multiprocessing.connection import Client, Listener

from applog import log
from launcher import grant_foreground


# The platform supplies, for this user's processes only:
#   - `FAMILY`: the multiprocessing.connection family of the addresses.
#   - `address(pid)`: where the process `pid` listens.
#   - `before_listening(address)`: clear the way to listen at this process's
#     own address.
#   - `listening_pids()`: the pids with an address that are still running,
#     this process's own included.
#   - `MAX_WATCHED`: how many processes `ExitWaiter.wait` takes at once.
#   - `ExitWaiter()`: `.usable`; `.wait(pids)` returns when one of them ends,
#     or `.wake()` is called, or sooner, and False once nothing can be waited
#     on any more; `.wake()` works from any thread.
if sys.platform == "win32":
    from win.peers import (
        FAMILY,
        MAX_WATCHED,
        ExitWaiter,
        address,
        before_listening,
        listening_pids,
    )
elif sys.platform == "darwin":
    from mac.peers import (
        FAMILY,
        MAX_WATCHED,
        ExitWaiter,
        address,
        before_listening,
        listening_pids,
    )
else:
    raise ImportError(f"No peer channel for {sys.platform}: the Windows one "
                      "is win/peers.py")

# A status answer comes from the peer's listener thread at once. A pause waits
# on the peer's GUI thread, which may be finishing an event first.
STATUS_TIMEOUT = 3.0
PAUSE_TIMEOUT = 15.0
# Switching Remote Control on waits for the peer's Claude to answer, which
# takes seconds.
REMOTE_TIMEOUT = 30.0

_MAX_MESSAGE = 64 * 1024


def _send(conn, message):
    conn.send_bytes(json.dumps(message).encode("utf-8"))


def _recv(conn, timeout):
    """The next message, or None on timeout, a closed pipe or bad JSON."""
    try:
        if timeout is not None and not conn.poll(timeout):
            return None
        data = conn.recv_bytes(_MAX_MESSAGE)
        message = json.loads(data.decode("utf-8"))
    except (EOFError, OSError, ValueError):
        return None
    return message if isinstance(message, dict) else None


# ---- the listening side --------------------------------------------------

_handlers = []
_prompt_takers = []
_prompt_names = {}        # taker -> describe(), see take_prompts
_noticers = {}            # taker -> notice(), see take_prompts
_lock_watchers = {}       # taker -> lock_state(), see take_prompts
_line_sayers = {}         # taker -> say_line(), see take_prompts
_remote_hosts = []
_handlers_lock = threading.Lock()
_listening = False
_reconfigure = None
_show_assistant = None
_speak_aloud = None
_drive_news = None


def serve(handler):
    """Register a window with this process's listener, starting it on first
    use. `handler` answers from the listener's thread:

    peer_status() -> dict, or {} if it cannot say
    peer_pause() -> {"paused": True, "pids": [its claude.exe pids]} once its
                    Claude is shutting down, or {"paused": False}
    peer_resume(), when the update has finished or its window has gone
    """
    _register(_handlers, handler)


def take_prompts(taker, describe=None, notice=None, lock_state=None,
                 say_line=None):
    """Register a window for spoken prompts. `taker(hwnd, text, how)`
    runs on the listener's thread and returns True if `hwnd` is its window
    and it has taken the text. It returns its own window's handle instead
    when it took words spoken to another of its windows on its behalf, such
    as a Self Drive dialog, so the speaker goes on talking to the project.
    `how` (`SPOKEN_*`) is how the words reached it.

    `describe()`: {"hwnd": its window, "name": its project}, for the listen
    lock to switch to it by name; None if it cannot be.

    `notice(hwnd, title, text, again)`: None if `hwnd` is not its window,
    else shows `text` in a dialog there, with a ticked checkbox labelled
    `again`, and returns once it is closed: (True for its OK button, whether
    the box was left ticked).

    `lock_state(hwnd, state)`: False if `hwnd` is not its window, else
    takes the listen lock's news of it (`LOCK_*`) and returns True at once.

    `say_line(hwnd, text)`: None if `hwnd` is not its window, else True if
    it has handed `text` to the screen reader, False if the reader would not
    hear it there."""
    with _handlers_lock:
        if describe is not None:
            _prompt_names[taker] = describe
        if notice is not None:
            _noticers[taker] = notice
        if lock_state is not None:
            _lock_watchers[taker] = lock_state
        if say_line is not None:
            _line_sayers[taker] = say_line
    _register(_prompt_takers, taker)


def host_remote(host):
    """Register a window that switches Remote Control on when asked.
    `host(folder)` runs on the listener's thread and returns None if `folder`
    is not its window's, else its answer: {"on": True, "name": the name the
    phone lists it under} or {"on": False, "reason": why not, in words}."""
    _register(_remote_hosts, host)


def _register(registry, item):
    with _handlers_lock:
        if item not in registry:
            registry.append(item)
    _start_listening()


def _start_listening():
    global _listening
    with _handlers_lock:
        if _listening:
            return
        _listening = True
    _listen()


def withdraw(handler, taker=None, host=None):
    """A window closing in a process that carries on."""
    with _handlers_lock:
        if handler in _handlers:
            _handlers.remove(handler)
        if taker in _prompt_takers:
            _prompt_takers.remove(taker)
        _prompt_names.pop(taker, None)
        _noticers.pop(taker, None)
        _lock_watchers.pop(taker, None)
        _line_sayers.pop(taker, None)
        if host in _remote_hosts:
            _remote_hosts.remove(host)


def local_handlers():
    """The windows registered in this process, for an update started in one
    of them to pause the others: `find` lists other processes only."""
    with _handlers_lock:
        return list(_handlers)


def on_reconfigure(callback):
    """`callback()` runs on the listener's thread when the switches change or
    a window opens, and answers whether this process is a background that
    will act on it. Only the background Claudio sets one.

    A background on its way out answers False, so a window that has just
    opened starts one of its own rather than counting on a process that is
    about to go.

    Starts the listener, which otherwise waits for a window to register: a
    background serving voice input alone has no window, and unreachable it
    never hears a switch change or a window opening."""
    global _reconfigure
    _reconfigure = callback
    _start_listening()


def on_show_assistant(callback):
    """`callback()` runs on the listener's thread when another window asks for
    the assistant, and answers whether this process will show it. Only the
    background Claudio sets one."""
    global _show_assistant
    _show_assistant = callback


def on_speak_aloud(callback):
    """`callback(text)` runs on the listener's thread when a window asks for
    a line to be said in the assistant's voice, and answers whether it was
    queued. Only the background Claudio sets one."""
    global _speak_aloud
    _speak_aloud = callback


def on_drive(callback):
    """`callback(pid, hwnd, on)` runs on the listener's thread when a window
    tells of a drive starting (`on` True) or ending in it, and answers whether
    it was taken. Only the background Claudio sets one."""
    global _drive_news
    _drive_news = callback


def speak_aloud(text):
    """Have the background Claudio say `text` in the assistant's voice. True
    if one has queued it; False if none is running or none could."""
    for pid in find():
        reply = _ask(pid, {"cmd": "speak", "text": text}, STATUS_TIMEOUT)
        if reply and reply.get("spoken"):
            return True
    return False


def _listen():
    own = address(os.getpid())
    try:
        before_listening(own)
        listener = Listener(own, family=FAMILY)
    except OSError as exc:
        # Without it this process is unreachable, and an update started
        # elsewhere counts its Claude as a session outside Claudio.
        log(f"no peer listener: {exc}", name="peers")
        return

    def accept_loop():
        while True:
            try:
                conn = listener.accept()
            except OSError as exc:
                # Not retried: a broken listener would fail again at once and
                # spin. The window is then unreachable, as above.
                log(f"peer listener stopped: {exc}", name="peers")
                return
            threading.Thread(target=_handle, args=(conn, _Process()),
                             daemon=True).start()

    threading.Thread(target=accept_loop, daemon=True).start()


def _handle(conn, handler):
    try:
        message = _recv(conn, STATUS_TIMEOUT)
        command = message.get("cmd") if message else None
        if command == "reconfigure":
            callback = _reconfigure
            _send(conn, {"background": bool(callback is not None
                                            and callback())})
        elif command == "status":
            _send(conn, handler.peer_status())
        elif command == "kind":
            _send(conn, {"background": _reconfigure is not None})
        elif command == "prompt":
            _send(conn, {"taken": _take_prompt(message)})
        elif command == "windows":
            _send(conn, {"windows": named_windows()})
        elif command == "notice":
            answer = _show_notice(message)
            _send(conn, {"ok": None if answer is None else answer[0],
                         "again": None if answer is None else answer[1]})
        elif command == "lock":
            _send(conn, {"ok": _tell_lock_state(message)})
        elif command == "say":
            _send(conn, {"said": _say_line(message)})
        elif command == "drive":
            _send(conn, {"taken": _tell_drive(message)})
        elif command == "speak":
            speaker, text = _speak_aloud, message.get("text")
            _send(conn, {"spoken": bool(speaker is not None
                                        and isinstance(text, str) and text
                                        and speaker(text))})
        elif command == "assistant":
            shower = _show_assistant
            _send(conn, {"showing": bool(shower is not None and shower())})
        elif command == "remote":
            _send(conn, _turn_on_remote(message) or {})
        elif command == "pause":
            reply = handler.peer_pause()
            _send(conn, reply)
            if reply.get("paused"):
                # Blocks until the resume message or a broken pipe; either
                # one means the update is over.
                _recv(conn, None)
                handler.peer_resume()
    except (EOFError, OSError):
        pass
    except Exception:
        # A thread of its own: unlogged, a window's failure would vanish.
        log(f"peer request failed: {traceback.format_exc()}", name="peers")
    finally:
        conn.close()


def named_windows():
    """This process's windows the listen lock can be switched to."""
    with _handlers_lock:
        describers = list(_prompt_names.values())
    named = []
    for describe in describers:
        try:
            window = describe()
        except Exception:
            log(f"a window could not name itself: {traceback.format_exc()}",
                name="peers")
            continue
        if window and isinstance(window.get("hwnd"), int) and window.get("name"):
            named.append(window)
    return named


def _show_notice(message):
    hwnd = message.get("hwnd")
    if not isinstance(hwnd, int):
        return None
    with _handlers_lock:
        noticers = list(_noticers.values())
    for notice in noticers:
        answer = notice(hwnd, str(message.get("title") or ""),
                        str(message.get("text") or ""),
                        str(message.get("again") or ""))
        if answer is not None:
            return answer
    return None


def _tell_lock_state(message):
    hwnd, state = message.get("hwnd"), message.get("state")
    if not isinstance(hwnd, int) or state not in LOCK_STATES:
        return False
    with _handlers_lock:
        watchers = list(_lock_watchers.values())
    return any(watch(hwnd, state) for watch in watchers)


def _tell_drive(message):
    pid, hwnd, on = message.get("pid"), message.get("hwnd"), message.get("on")
    callback = _drive_news
    if (callback is None or not isinstance(pid, int)
            or not isinstance(hwnd, int) or not isinstance(on, bool)):
        return False
    return bool(callback(pid, hwnd, on))


def _say_line(message):
    hwnd, text = message.get("hwnd"), message.get("text")
    if not isinstance(hwnd, int) or not isinstance(text, str) or not text:
        return False
    with _handlers_lock:
        sayers = list(_line_sayers.values())
    for say in sayers:
        said = say(hwnd, text)
        if said is not None:
            return said
    return False


def _take_prompt(message):
    hwnd, text = message.get("hwnd"), message.get("text")
    if not isinstance(hwnd, int) or not isinstance(text, str) or not text:
        return False
    how = message.get("how")
    if how not in SPOKEN_WAYS:
        how = SPOKEN_FRONT
    with _handlers_lock:
        takers = list(_prompt_takers)
    return first_taken(taker(hwnd, text, how) for taker in takers)


def first_taken(answers):
    """The first taker's answer that took the words, True or a window
    handle (see `take_prompts`), else False. Stops asking at that one."""
    return next((taken for taken in answers if taken), False)


def _turn_on_remote(message):
    folder = message.get("folder")
    if not isinstance(folder, str) or not folder:
        return None
    with _handlers_lock:
        hosts = list(_remote_hosts)
    for host in hosts:
        answer = host(folder)
        if answer is not None:
            return answer
    return None


class _Process:
    """Every window in this process, answering as one."""

    def __init__(self):
        self.handlers = local_handlers()

    def peer_status(self):
        answers = [a for a in (h.peer_status() for h in self.handlers) if a]
        if not answers:
            return {}
        return {
            "pid": os.getpid(),
            "title": "; ".join(a.get("title") or "Claudio" for a in answers),
            "busy": any(a.get("busy") for a in answers),
            "updating": any(a.get("updating") for a in answers),
        }

    def peer_pause(self):
        """All or nothing: one window refusing leaves the update unable to
        replace claude.exe, so the ones that did pause are resumed at once."""
        paused, pids = [], []
        for handler in self.handlers:
            try:
                reply = handler.peer_pause()
            except Exception:
                log(f"a window could not pause: {traceback.format_exc()}",
                    name="peers")
                reply = {}
            if not reply.get("paused"):
                _resume_each(paused)
                return {"paused": False}
            paused.append(handler)
            pids += [p for p in reply.get("pids") or [] if p not in pids]
        return {"paused": True, "pids": pids}

    def peer_resume(self):
        _resume_each(self.handlers)


def _resume_each(handlers):
    """One window failing to resume must not leave the rest paused."""
    for handler in handlers:
        try:
            handler.peer_resume()
        except Exception:
            log(f"a window could not resume: {traceback.format_exc()}",
                name="peers")


# ---- the updating side ---------------------------------------------------

def find():
    """Pids of this user's other Claudio windows."""
    own = os.getpid()
    return [pid for pid in listening_pids() if pid != own]


def project_window_elsewhere():
    """Whether another process holds a project window, as opposed to the
    background Claudio, which is the one process that sets `on_reconfigure`.
    A process that does not answer counts as a project window: it may be a
    Claudio too old to know the question. Blocks for up to STATUS_TIMEOUT a
    process, so never on the UI thread."""
    for pid in find():
        reply = _ask(pid, {"cmd": "kind"}, STATUS_TIMEOUT)
        if not reply or not reply.get("background"):
            return True
    return False


def _connect(pid):
    try:
        return Client(address(pid), family=FAMILY)
    except OSError:
        return None


def _ask(pid, message, timeout):
    """Send `message` to process `pid` and return its reply, or None when the
    process cannot be reached or does not answer within `timeout` seconds."""
    conn = _connect(pid)
    if conn is None:
        return None
    try:
        _send(conn, message)
        return _recv(conn, timeout)
    except OSError:
        return None
    finally:
        conn.close()


def status(pid):
    """The window's answer to peer_status(), or None if it gave none."""
    return _ask(pid, {"cmd": "status"}, STATUS_TIMEOUT)


def pause(pid):
    """Ask the window to pause. Returns (connection, reply) while it is
    paused, the connection to be handed to resume(); (None, reply or None)
    if it refused or did not answer."""
    conn = _connect(pid)
    if conn is None:
        return None, None
    try:
        _send(conn, {"cmd": "pause"})
        reply = _recv(conn, PAUSE_TIMEOUT)
    except OSError:
        reply = None
    if reply and reply.get("paused"):
        return conn, reply
    conn.close()
    return None, reply


def reconfigure_background():
    """Tell a running background Claudio to re-read its switches. True if one
    answered; False means none is running, or one too old to understand.
    Settings changed in one of the background's own windows reaches it
    directly, since `find` lists other processes only."""
    callback = _reconfigure
    if callback is not None:
        return bool(callback())
    answered = False
    # Every process is told, not only until one answers: each window that
    # predates the question still has to hear it.
    for pid in find():
        reply = _ask(pid, {"cmd": "reconfigure"}, STATUS_TIMEOUT)
        answered = answered or bool(reply and reply.get("background"))
    return answered


def show_assistant():
    """Ask a running background Claudio to put its assistant window on screen
    and in front. True if one is doing so; False means none is running, or one
    too old to understand. A window of the background's own asks its host
    directly, since `find` lists other processes only.

    THE RIGHT TO THE FOREGROUND IS GRANTED BEFORE THE ASK, not handed back
    afterwards: Windows refuses SetForegroundWindow to a process with no
    recent user input, which the background never has. Every Claudio asked
    gets it, the background not being tellable from the rest until it answers;
    an ordinary window raises nothing, so an unused grant simply lapses.
    """
    for pid in find():
        grant_foreground(pid)
        reply = _ask(pid, {"cmd": "assistant"}, STATUS_TIMEOUT)
        if reply and reply.get("showing"):
            return True
    return False


# How spoken words reach a window: with the voice key while it is in front,
# with the voice key from another app (it is the project being talked to),
# or from the listen lock.
SPOKEN_FRONT = "front"
SPOKEN_AWAY = "away"
SPOKEN_LOCK = "lock"
SPOKEN_WAYS = (SPOKEN_FRONT, SPOKEN_AWAY, SPOKEN_LOCK)


def send_prompt(pid, hwnd, text, how=SPOKEN_FRONT):
    """Offer spoken words to the window `hwnd` in process `pid`. True if it
    took them, or the handle of the project window that took them for it
    (see `take_prompts`), False if it is not a window that takes prompts,
    None if the process did not answer. `how`: see `take_prompts`."""
    reply = _ask(pid, {"cmd": "prompt", "hwnd": hwnd, "text": text,
                       "how": how}, STATUS_TIMEOUT)
    if reply is None:
        return None
    taken = reply.get("taken")
    if isinstance(taken, int) and not isinstance(taken, bool) and taken:
        return taken
    return bool(taken)


# How long a notice may stay open: the window showing it cancels it then
# (`MainFrame.show_notice`), and answers "not started".
NOTICE_TIMEOUT = 600.0
# How long past NOTICE_TIMEOUT the window may take to close the notice and
# answer.
NOTICE_GRACE = 5.0
# How long the asker waits for that answer. LONGER THAN THE WINDOW'S OWN
# LIMIT: no answer reads as a notice that could not be shown, which the
# listen lock meets by reading its explanation aloud and opening the
# microphone, so an asker giving up at the same moment would open the
# microphone on a user who left the notice unanswered.
NOTICE_WAIT = NOTICE_TIMEOUT + 2 * NOTICE_GRACE


def show_notice(pid, hwnd, title, text, again):
    """Show `text` in a dialog over the window `hwnd` in process `pid`, with
    a ticked checkbox labelled `again`, and wait for it to be closed. (True
    for OK, whether the box was left ticked), or None if it could not be
    shown there: the process did not answer, is a Claudio too old to know
    the request, or has no such window."""
    reply = _ask(pid, {"cmd": "notice", "hwnd": hwnd, "title": title,
                       "text": text, "again": again}, NOTICE_WAIT)
    if not reply or reply.get("ok") is None:
        return None
    # A Claudio from before the checkbox sends no "again": ask next time.
    return bool(reply["ok"]), reply.get("again") is not False


# What the listener tells a window it talks to. The listen lock has started
# talking to it, has ended, or has moved on to something else while staying
# on. Speech for it has started or stopped, from the lock or from the voice
# key pressed in another app. The voice key has moved on to something else
# (VOICE_MOVED), so its replies are no longer read from other apps.
LOCK_ON = "on"
LOCK_OFF = "off"
LOCK_AWAY = "away"
LOCK_HEARING = "hearing"
LOCK_QUIET = "quiet"
VOICE_MOVED = "moved"
LOCK_STATES = (LOCK_ON, LOCK_OFF, LOCK_AWAY, LOCK_HEARING, LOCK_QUIET,
               VOICE_MOVED)


def lock_state(pid, hwnd, state):
    """Tell the window `hwnd` in process `pid` the listen lock's `state`.
    True if it took it, None if the process did not answer."""
    reply = _ask(pid, {"cmd": "lock", "hwnd": hwnd, "state": state},
                 STATUS_TIMEOUT)
    return None if reply is None else bool(reply.get("ok"))


def say_line(pid, hwnd, text):
    """Have the window `hwnd` in process `pid` give `text` to the screen
    reader, as its own words. True if it did, False if the reader would not
    hear it there (the window is not in front), None if the process did not
    answer or is a Claudio too old to know the request."""
    reply = _ask(pid, {"cmd": "say", "hwnd": hwnd, "text": text},
                 STATUS_TIMEOUT)
    if not reply or reply.get("said") is None:
        return None
    return bool(reply["said"])


def windows(pid):
    """The project windows in process `pid`, as `named_windows` gives them,
    or None if it did not answer."""
    reply = _ask(pid, {"cmd": "windows"}, STATUS_TIMEOUT)
    if not reply or not isinstance(reply.get("windows"), list):
        return None
    return reply["windows"]


def turn_on_remote(pid, folder):
    """Ask the window on `folder` in process `pid` to switch Remote Control on.
    Its answer (see `host_remote`), or None if none came: the process has gone,
    is a Claudio too old to understand, or has no window on that folder."""
    return _ask(pid, {"cmd": "remote", "folder": folder},
                REMOTE_TIMEOUT) or None


_drive_outbox = queue.Queue()
_drive_sender = None
_drive_sender_lock = threading.Lock()


def tell_drive(hwnd, on):
    """Tell the background Claudio a drive has started (`on` True) or ended
    in this process's window `hwnd`. Returns at once.

    SENT IN ORDER ON ONE THREAD. A drive that fails to start ends
    milliseconds after it began, and on threads of their own the end could
    arrive first, leaving the background sending every word to a drive that
    is over."""
    _drive_outbox.put((hwnd, bool(on)))
    global _drive_sender
    with _drive_sender_lock:
        if _drive_sender is None:
            _drive_sender = threading.Thread(target=_send_drive_news,
                                             name="peers-drive", daemon=True)
            _drive_sender.start()


def _send_drive_news():
    while True:
        hwnd, on = _drive_outbox.get()
        news = {"cmd": "drive", "pid": os.getpid(), "hwnd": hwnd, "on": on}
        try:
            # A window of the background's own tells it directly, since
            # `find` lists other processes only.
            if _tell_drive(news):
                continue
            for pid in find():
                reply = _ask(pid, news, STATUS_TIMEOUT)
                if reply and reply.get("taken"):
                    break
        # Broad: this thread carries every later piece of news, so one
        # failure must not end it.
        except Exception:
            log(f"drive news not sent:{traceback.format_exc()}",
                name="peers")


def resume(conn):
    """End a pause. Closing alone would do it; the message makes it explicit."""
    try:
        _send(conn, {"cmd": "resume"})
    except OSError:
        pass
    finally:
        conn.close()


# ---- watching for the last window ----------------------------------------

class WindowWatch:
    """Calls back when the set of this user's other Claudio processes changes.

    The wait is on the processes themselves rather than a poll of the
    addresses, so a window that crashes is noticed as fast as one that
    closed, and windows that live for days cost nothing while they do.

    A process STARTING cannot be waited on, so new windows arrive the other
    way: one that opens sends `reconfigure` to the others, and whoever
    handles that calls `rearm`.
    """

    def __init__(self, on_change):
        """`on_change()` runs on the watching thread when the set of
        processes differs from the last look. It is a nudge to count again,
        not a count: several windows closing together give one call."""
        self._on_change = on_change
        self._waiter = ExitWaiter()
        self._stop = False
        self._thread = threading.Thread(target=self._run, name="window-watch",
                                        daemon=True)

    def start(self):
        if self._waiter.usable:
            self._thread.start()

    def rearm(self):
        """The set of windows may have grown: wait on the new one too."""
        self._waiter.wake()

    def stop(self):
        self._stop = True
        self._waiter.wake()

    def _run(self):
        seen = None
        while not self._stop:
            pids = tuple(find()[:MAX_WATCHED])
            if seen is not None and pids != seen:
                self._on_change()
            seen = pids
            if self._stop:
                return
            if not self._waiter.wait(pids):
                return
