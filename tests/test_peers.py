"""Windows pausing one another for a Claude update: a real second process
listening at its address, as another Claudio window would."""

import os
import subprocess
import sys

import pytest

import peers
from helpers import peer_process


# The other window: answers as a busy window would, and reports each pause and
# resume on stdout.
PEER = r"""
import sys
sys.path.insert(0, sys.argv[1])
import peers

class Handler:
    def peer_status(self):
        return {"pid": __import__("os").getpid(), "title": "Other", "busy": True,
                "updating": False}
    def peer_pause(self):
        print("paused", flush=True)
        return {"paused": True, "pids": [123]}
    def peer_resume(self):
        print("resumed", flush=True)

def take(hwnd, text, how):
    if hwnd != 42:
        return False
    print(how + " " + text, flush=True)
    return True

def notice(hwnd, title, text, again):
    if hwnd != 42:
        return None
    print("notice " + title + ": " + text + " / " + again, flush=True)
    return text == "start", text != "no"

def say_line(hwnd, text):
    if hwnd != 42:
        return None
    print("say " + text, flush=True)
    return text != "behind"

def host(folder):
    if folder != r"C:\Projects\Hydra":
        return None
    return {"on": True, "name": "Claudio: Hydra"}

peers.serve(Handler())
peers.take_prompts(take, lambda: {"hwnd": 42, "name": "Hydra"}, notice,
                   say_line=say_line)
peers.host_remote(host)
peers.on_speak_aloud(lambda text: print("aloud " + text, flush=True) or True)
print(__import__("os").getpid(), flush=True)
sys.stdin.read()
"""


@pytest.fixture
def peer():
    with peer_process(PEER) as proc:
        yield proc


def _wait_line(proc):
    return proc.stdout.readline().strip()


def test_another_window_is_found_and_answers(peer):
    assert peer.peer_pid in peers.find()
    assert os.getpid() not in peers.find()
    answer = peers.status(peer.peer_pid)
    assert answer["pid"] == peer.peer_pid and answer["busy"] is True


def test_a_pause_holds_until_the_resume(peer):
    conn, reply = peers.pause(peer.peer_pid)
    assert conn is not None and reply["pids"] == [123]
    assert _wait_line(peer) == "paused"
    peers.resume(conn)
    assert _wait_line(peer) == "resumed"


def test_a_broken_connection_resumes_the_window(peer):
    # The updating window crashing part way must not leave this one paused.
    conn, _reply = peers.pause(peer.peer_pid)
    assert _wait_line(peer) == "paused"
    conn.close()
    assert _wait_line(peer) == "resumed"


def test_a_window_that_has_gone_is_not_reached():
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    assert proc.pid not in peers.find()
    assert peers.status(proc.pid) is None
    assert peers.pause(proc.pid) == (None, None)


def test_spoken_words_go_to_the_window_they_were_meant_for(peer):
    assert peers.send_prompt(peer.peer_pid, 42, "Check the tests") is True
    assert _wait_line(peer) == "front Check the tests"


@pytest.mark.parametrize("how", [peers.SPOKEN_AWAY, peers.SPOKEN_LOCK])
def test_how_the_words_came_is_sent_with_them(peer, how):
    assert peers.send_prompt(peer.peer_pid, 42, "Check the tests",
                             how) is True
    assert _wait_line(peer) == f"{how} Check the tests"


def test_spoken_words_for_another_window_are_not_taken(peer):
    # Its dialog was in front, or a window that takes no prompts.
    assert peers.send_prompt(peer.peer_pid, 7, "Check the tests") is False


def test_spoken_words_for_a_window_that_has_gone_get_no_answer():
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    assert peers.send_prompt(proc.pid, 42, "Hello") is None


def test_the_window_on_a_folder_switches_remote_control_on(peer):
    assert peers.turn_on_remote(peer.peer_pid, r"C:\Projects\Hydra") == {
        "on": True, "name": "Claudio: Hydra"}


def test_a_process_with_no_window_on_the_folder_gives_no_answer(peer):
    assert peers.turn_on_remote(peer.peer_pid, r"C:\Projects\Dial") is None


# ---- noticing the last window go -------------------------------------------

def _watch(monkeypatch, pids):
    """A WindowWatch over `pids`, with an event set on every callback."""
    import threading

    monkeypatch.setattr(peers, "find", lambda: list(pids))
    fired = threading.Event()
    watch = peers.WindowWatch(fired.set)
    watch.start()
    return watch, fired


def test_a_window_ending_is_noticed(monkeypatch):
    proc = subprocess.Popen([sys.executable, "-c", "import time;"
                             "time.sleep(30)"])
    pids = [proc.pid]
    watch, fired = _watch(monkeypatch, pids)
    try:
        assert not fired.wait(0.3)
        proc.kill()
        proc.wait()
        pids.clear()
        assert fired.wait(5)
    finally:
        watch.stop()
        proc.kill()


def test_a_window_opening_is_not_an_ending(monkeypatch):
    """Rearm is how a new window joins the wait. It must not read as one
    going, or the background would count itself out while windows open."""
    first = subprocess.Popen([sys.executable, "-c", "import time;"
                              "time.sleep(30)"])
    second = subprocess.Popen([sys.executable, "-c", "import time;"
                               "time.sleep(30)"])
    pids = [first.pid]
    watch, fired = _watch(monkeypatch, pids)
    try:
        pids.append(second.pid)
        watch.rearm()
        assert fired.wait(5)        # the set grew, which is worth a look
        fired.clear()
        assert not fired.wait(0.3)  # and then nothing, with both alive
    finally:
        watch.stop()
        first.kill()
        second.kill()


class _Window:
    def __init__(self, fails=False):
        self.fails = fails
        self.events = []

    def peer_pause(self):
        if self.fails:
            raise RuntimeError("no engine")
        self.events.append("paused")
        return {"paused": True, "pids": [1]}

    def peer_resume(self):
        self.events.append("resumed")


def test_a_window_failing_to_pause_resumes_the_ones_already_paused():
    first, second = _Window(), _Window(fails=True)
    process = peers._Process.__new__(peers._Process)
    process.handlers = [first, second]
    assert process.peer_pause() == {"paused": False}
    assert first.events == ["paused", "resumed"]


# A background with no window of its own, as with voice input alone.
BACKGROUND = r"""
import sys
sys.path.insert(0, sys.argv[1])
import peers

peers.on_reconfigure(lambda: True)
print(__import__("os").getpid(), flush=True)
sys.stdin.read()
"""


def test_a_background_with_no_window_answers_reconfigure(monkeypatch):
    with peer_process(BACKGROUND) as proc:
        assert proc.peer_pid in peers.find()
        # Only this peer: the real find would ask every Claudio on the machine.
        monkeypatch.setattr(peers, "find", lambda: [proc.peer_pid])
        assert peers.reconfigure_background() is True


def test_a_notice_is_shown_over_its_window_and_answered_when_closed(peer):
    assert peers.show_notice(peer.peer_pid, 42, "Listen lock", "start",
                             "Again") == (True, True)
    assert _wait_line(peer) == "notice Listen lock: start / Again"
    assert peers.show_notice(peer.peer_pid, 42, "Listen lock", "no",
                             "Again") == (False, False)
    assert _wait_line(peer) == "notice Listen lock: no / Again"
    # Not one of its windows: nothing shown.
    assert peers.show_notice(peer.peer_pid, 7, "Listen lock", "start",
                             "Again") is None


def test_the_asker_outwaits_the_windows_own_limit_on_a_notice(monkeypatch):
    # No answer reads as "could not be shown", which opens the microphone.
    waited = []
    monkeypatch.setattr(peers, "_ask",
                        lambda pid, request, timeout: waited.append(timeout))
    peers.show_notice(1, 42, "Listen lock", "start", "Again")
    assert waited[0] > peers.NOTICE_TIMEOUT + peers.NOTICE_GRACE


def test_a_window_speaks_a_line_for_the_listen_lock(peer):
    assert peers.say_line(peer.peer_pid, 42, "Listening.") is True
    assert _wait_line(peer) == "say Listening."
    # In the window, but not in front: VoiceOver would not hear it.
    assert peers.say_line(peer.peer_pid, 42, "behind") is False
    assert _wait_line(peer) == "say behind"
    # Not one of its windows.
    assert peers.say_line(peer.peer_pid, 7, "Listening.") is False


def test_the_background_says_a_line_in_the_assistants_voice(peer, monkeypatch):
    monkeypatch.setattr(peers, "find", lambda: [peer.peer_pid])
    assert peers.speak_aloud("Here is the reply.") is True
    assert _wait_line(peer) == "aloud Here is the reply."


def test_with_no_background_nothing_says_it(monkeypatch):
    monkeypatch.setattr(peers, "find", lambda: [])
    assert peers.speak_aloud("Here is the reply.") is False


def test_a_peer_lists_its_project_windows_by_name(peer):
    assert peers.windows(peer.peer_pid) == [{"hwnd": 42, "name": "Hydra"}]
