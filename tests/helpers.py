"""Fakes, builders and waits shared by the tests."""

import ast
import asyncio
import contextlib
import functools
import json
import os
import pathlib
import subprocess
import sys
import time
from typing import NamedTuple

import pytest


# For a test of behaviour only Windows has, such as its command-line quoting.
windows_only = pytest.mark.skipif(sys.platform != "win32",
                                  reason="Windows behaviour")

# For a test of the double taps (`voice.keys`).
double_taps = pytest.mark.skipif(sys.platform == "darwin",
                                 reason="a Mac offers key combinations only")

PROJECT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "Project"))


def settle(done, seconds=2.0):
    """Wait for work a component put on a thread of its own."""
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            if done():
                return True
        except (IndexError, KeyError):
            # A condition that indexes a list or dict the thread is still
            # filling raises until the item arrives.
            pass
        time.sleep(0.01)
    return False


class Source(NamedTuple):
    path: pathlib.Path  # relative to Project
    text: str
    tree: ast.Module


@functools.cache
def project_sources():
    """Every Python file under Project, read and parsed once for the run, in
    path order. The trees are shared, so a test must not change them."""
    root = pathlib.Path(PROJECT)
    sources = []
    for path in sorted(root.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        sources.append(Source(path.relative_to(root), text,
                              ast.parse(text, str(path))))
    return tuple(sources)


def index_json(version="1.29.0",
               url="https://updates.example.com/ClaudioSetup.exe",
               sha256="a" * 64, notes="Fixed a thing.", released="2026-10-24",
               **extra):
    """An update index as the publishing tool writes it: json.dumps with an
    indent and a trailing newline. The exact bytes matter because they are
    what gets signed. A field given as None is left out."""
    document = {"version": version, "url": url, "sha256": sha256,
                "notes": notes, "released": released, **extra}
    document = {k: v for k, v in document.items() if v is not None}
    return json.dumps(document, indent=2, ensure_ascii=False).encode() + b"\n"


def heard_name(window):
    """The name a screen reader announces for `window`, read through UI
    Automation. wx's own GetName is not it: SetName never reaches a reader,
    which names most controls after the static text created just before
    them. On a Mac, the AppKit element's accessibility label, else its title,
    which is what VoiceOver reads; a multiline text box is the text view
    inside wx's scroll view. The labels are named there as the window is
    shown (`control_names`), which a test's hidden window never is, so that
    is done here first."""
    if sys.platform == "darwin":
        import objc
        import wx

        from ui import control_names

        control_names.name_from_labels(wx.GetTopLevelParent(window))
        view = objc.objc_object(c_void_p=window.GetHandle())
        if view.respondsToSelector_("documentView") and view.documentView():
            view = view.documentView()
        return str(view.accessibilityLabel() or view.accessibilityTitle() or "")
    from win.selfdrive import uia

    return uia.automation().element_from_handle(window.GetHandle()).name()


def controls(window):
    """Every window inside `window`, depth first, in creation order."""
    for child in window.GetChildren():
        yield child
        yield from controls(child)


def tab_stops(window):
    """The controls Tab reaches in `window`, in order: shown, enabled and
    taking focus. Tab order is creation order. A panel only holds controls,
    and a hidden window, such as a notebook page not on show, hides
    everything in it."""
    import wx

    found = []
    for child in window.GetChildren():
        if not child.IsShown():
            continue
        if (not isinstance(child, wx.Panel) and child.AcceptsFocus()
                and child.IsEnabled()):
            found.append(child)
        found.extend(tab_stops(child))
    return found


def settings_arguments():
    """A fresh dict of the arguments App settings needs to be built, every
    screen reader switch on."""
    from ui.native_transcript import READER_SWITCHES

    return {
        "sound_enabled": True, "background_mode": "half",
        "speak_responses": True, "detail": "full",
        "show_thinking": False, "stream_log": False, "cue_states": [],
        "thinking_style": None, "thinking_styles": [],
        "reader_switches": [(key, label, True)
                            for key, label in READER_SWITCHES]}


class FakeTray:
    """The background's notification area icon, recording its tooltip and
    whether it was removed."""

    def __init__(self, _host, tooltip):
        self.gone = False
        self.tooltip = tooltip

    def set_tooltip(self, text):
        self.tooltip = text

    def RemoveIcon(self):
        self.gone = True

    def Destroy(self):
        pass


class Clock:
    """Time that moves only when something sleeps on it."""

    def __init__(self, now=0.0):
        self.now = now

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class Inline:
    """`worker.run_off_ui` answering at once, on the calling thread: `done`
    gets the result, or `failed`, when there is one, what `work` raised.
    Each call's owner is kept in `owners`."""

    def __init__(self):
        self.owners = []

    def __call__(self, work, done, failed=None, *, owner=None, name=None):
        self.owners.append(owner)
        try:
            result = work()
        except Exception as exc:  # noqa: BLE001 - as run_off_ui catches
            if failed is not None:
                failed(exc)
            return
        done(result)


class Screen:
    """Lines that change after a given number of readings."""

    def __init__(self, *frames):
        self._frames = list(frames)
        self.reads = 0

    def lines(self, containing):
        frame = self._frames[min(self.reads, len(self._frames) - 1)]
        self.reads += 1
        if containing is None:
            return list(frame)
        return [line for line in frame if containing.casefold() in line.casefold()]


class FakeNarrator:
    """Records what the driver would have said, and never makes a sound."""

    channel_name = "fake"

    def __init__(self):
        self.said = []
        # The lines asked for `aloud`, which a silent drive still speaks.
        self.aloud = []
        self.silent = False
        self.shut_down = False
        self.quiet = 99.0
        self.silenced = 0
        self.cues = []

    def announce(self, text, interrupt=False, aloud=False, **_kw):
        self.said.append(text)
        if aloud:
            self.aloud.append(text)

    def fall_silent(self):
        self.silenced += 1

    def cue(self, name, aloud=False):
        self.cues.append(name)

    def say(self, text, aloud=False, **_kw):
        self.announce(text, aloud=aloud)

    def quiet_for(self):
        return self.quiet

    def shutdown(self):
        self.shut_down = True


class FakeRun:
    """Enough of a Run to see which of its lifecycle calls were made."""

    def __init__(self, task="", mode=None):
        self.task = task
        self.mode = mode
        self.target = None
        self.calls = []
        self._aborted = False
        self._paused = False
        # What the user typed on taking over, as `Run.take_pending_message`
        # gives it once.
        self.pending = None

    def wait_out_pause(self):
        self.calls.append(("wait_out_pause", None))

    def take_pending_message(self):
        said, self.pending = self.pending, None
        return said

    def begin(self, on_claimed=None, user_window=None):
        self.calls.append(("begin", None))
        self.user_window = user_window
        if on_claimed is not None:
            on_claimed()

    def abort(self):
        self.calls.append(("abort", None))
        self._aborted = True

    def aborted(self):
        return self._aborted

    def paused(self):
        return self._paused

    def opened(self):
        self.calls.append(("opened", None))

    def end(self, *_args):
        self.calls.append(("end", None))


class FakeEngine:
    def __init__(self, run=None, on_event=None):
        self.run = run
        self.on_event = on_event
        self.calls = []

    def start(self):
        self.calls.append(("start", None))

    def send(self, text):
        self.calls.append(("send", text))

    def interrupt(self):
        self.calls.append(("interrupt", None))

    def shutdown(self):
        self.calls.append(("shutdown", None))


class QuietChannel:
    """A channel that cannot act and hears nothing."""

    acts = False

    def closed(self, _target):
        return False

    def heard(self):
        return []

    def heard_settled(self):
        return []


class FakeGate:
    """A gate that gives every step the same answer and never pauses."""

    def __init__(self, answer=None):
        from selfdrive import choices

        self.answer = choices.CONTINUE if answer is None else answer
        self.paused_by = None
        self.pauses = 0

    def ask(self, description, always=False):
        return self.answer

    def hold(self, description=None):
        pass

    def announce_step(self, description):
        return True

    def paused(self):
        return False

    def aborted(self):
        return False


class ToolRun:
    """The part of a Run the Self Drive tools call, with no gate and no
    speech. `act` records each step in `steps` and performs it; `heard`
    gives `heard` once, then nothing."""

    def __init__(self, channel, target, heard=()):
        self.channel = channel
        self.target = target
        self.steps = []
        self._heard = [list(heard)]

    def target_closed(self):
        return None

    def heard(self):
        return self._heard.pop(0) if self._heard else []

    def take_pending_message(self):
        return None

    def aborted(self):
        return False

    def act(self, description, perform, _always=False, _needs=None):
        self.steps.append(description)
        result = perform()
        return {"outcome": "done", "detail": result.detail, **result.as_dict()}


class UiaElement:
    """A UI Automation element as `selfdrive.uia` wraps it. Its runtime id is
    `identity`, or else one of its own."""

    def __init__(self, control, name="", rect=None, identity=None):
        self._control = control
        self._name = name
        self._rect = rect
        self._identity = (id(self),) if identity is None else identity
        self.released = False

    def control_type(self):
        return self._control

    def name(self):
        return self._name

    def bounding_rect(self):
        return self._rect

    def runtime_id(self):
        return self._identity

    def release(self):
        self.released = True


class UiaArray(list):
    """An element array as UI Automation returns it, which is released."""

    def release(self):
        pass


class UiaTree:
    """A window's element whose `find_all` gives `elements`, in order."""

    def __init__(self, elements):
        self.elements = list(elements)

    def find_all(self, _condition):
        return self

    def __len__(self):
        return len(self.elements)

    def __getitem__(self, index):
        return self.elements[index]

    def release(self):
        pass


class FakeAutomation:
    """The automation client, with the element for each window handle in
    `by_handle`."""

    def __init__(self, by_handle):
        self.by_handle = by_handle

    def raw_walker(self):
        return None

    def element_from_handle(self, hwnd):
        return self.by_handle[hwnd]

    def true_condition(self):
        return None


def bare_run(channel, gate=None, narrator=None, reader=None, target=None):
    """A Run as `begin` leaves it, without watching or speaking.

    Built by the real constructor, so it has every attribute Run reads."""
    from selfdrive.run import Run

    run = Run(narrator or FakeNarrator(), channel, "")
    run._gate = gate
    run._reader = reader
    run.target = target
    return run


class FakeDriveWindow:
    """Stands in for `DriveWindow`: records each dialog opened, and `answer`
    presses a button of the one open now."""

    def __init__(self):
        self.calls = []
        self.choose = None

    def ask(self, text, choose):
        self.calls.append(("ask", text))
        self.choose = choose

    def pause(self, text, choose):
        self.calls.append(("pause", text))
        self.choose = choose

    def answer(self, action):
        choose, self.choose = self.choose, None
        if choose is None:
            return False
        self.calls.append(("answered", action))
        choose(action)
        return True

    def close(self):
        self.calls.append(("close",))


class FakeWatcher:
    """Stands in for the presence watcher. `input` is what the next
    `take_input` hands out: the keys and clicks seen, and whether any acted."""

    def __init__(self):
        self.calls = []
        self.turns = []
        self.input = ([], False)
        self.target_pid = None

    def take_input(self):
        taken, self.input = self.input, ([], False)
        return taken

    def disarm(self):
        self.calls.append("disarm")

    def rearm(self):
        self.calls.append("rearm")

    def turn(self, on):
        self.turns.append(on)


def wired_run(channel, mode, task="", narrator=None, target=None, **kwargs):
    """A Run wired as `begin` wires it, with fakes for the dialog, the
    watcher and the voice. `kwargs` go to the Run.

    Returns the run, its gate, narrator and window."""
    from selfdrive.gate import Gate
    from selfdrive.run import Run

    narrator = narrator or FakeNarrator()
    window = FakeDriveWindow()
    run = Run(narrator, channel, task, mode=mode, window=window, **kwargs)
    gate = Gate(narrator, mode=mode)
    gate.on_ask = run._ask_in_window
    gate.on_pause_change = run._on_pause_change
    gate.on_paused_take_over = run._paused_take_over
    run._gate = gate
    run._watcher = FakeWatcher()
    run.target = target
    return run, gate, narrator, window


def call_tool(run, name, args):
    """Call one Self Drive tool's handler against `run`; return its result."""
    from selfdrive import tools

    one = {item.name: item for item in tools.build_tools(run)}[name]
    return asyncio.run(one.handler(args))


def patch_driver(monkeypatch, narrator):
    """Swap the driver's narrator and runs for fakes; return the runs made."""
    from selfdrive import driver as drivers

    made = []

    def make_run(_narrator, _channel, task, **kwargs):
        made.append(FakeRun(task, kwargs.get("mode")))
        made[-1].kwargs = kwargs
        return made[-1]

    monkeypatch.setattr(drivers.narration, "Narrator", lambda **_kw: narrator)
    monkeypatch.setattr(drivers.runs, "Run", make_run)
    return made


@contextlib.contextmanager
def peer_process(script):
    """Run `script` as another Claudio process, with the Project folder as
    its argv[1]. The script prints its pid first, and the process carries it
    as `peer_pid`; closing its stdin ends it."""
    proc = subprocess.Popen(  # noqa: S603 - this Python, the test's script
        [sys.executable, "-c", script, PROJECT],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    # Not proc.pid: a venv's python.exe is a launcher that runs the real
    # interpreter as a child.
    proc.peer_pid = int(proc.stdout.readline())
    try:
        yield proc
    finally:
        proc.stdin.close()
        proc.wait(timeout=10)


def control_list(*items, **asked):
    """`items`, each a control read in full, gathered as a window's walk
    gathers them. `asked` is what `selfdrive.reading.Controls` takes."""
    from selfdrive.reading import Controls

    found = Controls(**asked)
    for item in items:
        if found.number(item.control, item.name, item.identity, item.popup):
            found.add(item)
    return found
