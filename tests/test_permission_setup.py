"""Setup's permissions step: each permission explained before it is asked
for, skipped ones put off for the summary, and one switched on in the
system's settings waited for."""

import dataclasses
import sys

import pytest


wx = pytest.importorskip("wx")

from permission_step import Step  # noqa: E402
from ui import permission_setup  # noqa: E402
from ui.permission_setup import PermissionSetup  # noqa: E402


def step(key, granted=None, in_settings=False, asked=None):
    return Step(key=key, title=key.title(), why=f"Why {key}.",
                how=f"How {key}.", done=f"{key} done.", later=f"{key} later.",
                granted=lambda: granted,
                ask=lambda: asked.append(key) if asked is not None else None,
                in_settings=in_settings)


@pytest.fixture
def run(monkeypatch):
    """Runs a PermissionSetup with the dialogs answered from `answers`, a
    list of wx ids in the order the dialogs open, every deferred call made
    at once."""
    shown = []
    answers = []
    queue = []
    monkeypatch.setattr(permission_setup.wx, "CallAfter",
                        lambda work, *args: queue.append(lambda: work(*args)))
    monkeypatch.setattr(permission_setup, "run_off_ui",
                        lambda work, done, failed=None, **_kw: done(work()))
    monkeypatch.setattr(permission_setup, "_when_back",
                        lambda window, then, **_kw: queue.append(then))

    class Dialog:
        def __init__(self, parent, *args):
            self.args = args
            shown.append(args)

        def ShowModal(self):
            answer = answers.pop(0)
            # A step's Continue asks, as the real dialog's button does.
            if answer == wx.ID_OK and len(self.args) == 3:
                self.args[2](self)
            return answer

        def EndModal(self, code):
            pass

        def stop_watching(self):
            shown.append("stopped watching")

        def Destroy(self):
            pass

    monkeypatch.setattr(permission_setup, "StepDialog", Dialog)
    monkeypatch.setattr(permission_setup, "WaitDialog", Dialog)

    def go(steps, *ids):
        answers.extend(ids)
        result = {}
        record = permission_setup.Answers()
        PermissionSetup(object(), steps,
                        lambda: result.update(done=record.done,
                                              later=record.later),
                        answers=record).start()
        while queue:
            queue.pop(0)()
        return result, shown

    return go


def test_each_is_explained_then_asked_for_in_turn(run):
    asked = []
    result, shown = run([step("microphone", True, asked=asked),
                         step("documents", None, asked=asked)],
                        wx.ID_OK, wx.ID_OK)
    assert asked == ["microphone", "documents"]
    assert result == {"done": ["microphone done.", "documents done."],
                      "later": []}
    titles = [args[0] for args in shown]
    assert titles == ["Permissions, 1 of 2: Microphone",
                      "Permissions, 2 of 2: Documents"]
    # The first says what the step is for; the rest go straight to theirs.
    assert "one at a time" in shown[0][1] and "one at a time" not in shown[1][1]


def test_a_skipped_one_is_not_asked_for_and_is_put_off(run):
    asked = []
    result, _shown = run([step("microphone", asked=asked)], wx.ID_CANCEL)
    assert asked == [] and result["later"] == ["microphone later."]


def test_one_refused_in_the_systems_prompt_is_put_off(run):
    result, _shown = run([step("microphone", False)], wx.ID_OK)
    assert result == {"done": [], "later": ["microphone later."]}


def test_one_switched_on_in_settings_is_waited_for_and_said(run):
    result, shown = run([step("accessibility", in_settings=True),
                         step("documents")],
                        wx.ID_OK, wx.ID_OK, wx.ID_OK)
    assert result["done"] == ["accessibility done.", "documents done."]
    dialogs = [args for args in shown if args != "stopped watching"]
    # The wait's step, then the next one, which opens with the news.
    assert dialogs[1][0].key == "accessibility"
    assert dialogs[2][1].startswith("Accessibility is on.")


def test_one_that_needs_a_new_process_asks_for_a_reopen(run, monkeypatch):
    """Screen Recording, given while Claudio runs, works only in a process
    started after it, so the summary's Start Claudio reopens."""
    records = []
    real = permission_setup.Answers
    monkeypatch.setattr(permission_setup, "Answers",
                        lambda: records.append(real()) or records[-1])
    screen = dataclasses.replace(
        step("screen_recording", in_settings=True), restart=True,
        reopened="screen_recording works.")
    result, _shown = run([screen], wx.ID_OK, wx.ID_OK)
    assert result["done"] == ["screen_recording works."]
    assert records[0].reopen is True


def test_each_step_is_saved_as_asked_and_as_answered(run, monkeypatch):
    """So a Claudio quit part-way through carries on at the step it was on."""
    saved = []

    class Saving(permission_setup.Answers):
        def save(self):
            saved.append((self.asking, list(self.answered)))

    monkeypatch.setattr(permission_setup, "Answers", Saving)
    run([step("microphone"), step("documents")], wx.ID_OK, wx.ID_CANCEL)
    assert saved == [("microphone", []), (None, ["microphone"]),
                     ("documents", ["microphone"]),
                     (None, ["microphone", "documents"])]


def test_a_wait_given_up_puts_it_off(run):
    result, shown = run([step("accessibility", in_settings=True)],
                        wx.ID_OK, wx.ID_CANCEL)
    assert result["later"] == ["accessibility later."]
    # Its timer is stopped before the dialog goes, or its next tick reaches
    # a destroyed dialog and crashes the app.
    assert shown[-1] == "stopped watching"


def test_skip_pressed_just_after_it_was_switched_on_counts_as_given(run):
    result, _shown = run([step("accessibility", True, in_settings=True)],
                         wx.ID_OK, wx.ID_CANCEL)
    assert result == {"done": ["accessibility done."], "later": []}


def test_every_step_shown_is_marked_offered(run):
    offered = []
    first = step("accessibility")
    first.offered = lambda: offered.append("accessibility")
    run([first], wx.ID_CANCEL)
    assert offered == ["accessibility"]


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS's permissions")
def test_the_mac_asks_only_for_what_the_features_need(monkeypatch):
    from mac import permissions

    for name in ("_microphone", "_accessibility", "_reader_audio",
                 "_documents", "_screen_capture"):
        monkeypatch.setattr(permissions, name,
                            lambda name=name: step(name.strip("_")))

    def keys(voice=True, assistant=False, self_drive=False):
        return [s.key for s in permissions.steps(voice, assistant,
                                                 self_drive)]

    assert keys(voice=False) == ["reader_audio"]
    # macOS's own prompts first, then the two turned on in System Settings.
    assert keys(assistant=True, self_drive=True) == [
        "microphone", "reader_audio", "documents", "accessibility",
        "screen_capture"]
    # Self Drive cannot work without Accessibility.
    assert keys(voice=False, self_drive=True) == [
        "reader_audio", "accessibility", "screen_capture"]
    assert keys() == ["microphone", "reader_audio", "accessibility"]


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS's permissions")
def test_the_macs_real_steps_build(monkeypatch):
    """Built for real, as setup and the Permissions tab build them: every
    check is a read, so nothing is asked of macOS."""
    from mac import permissions

    every = permissions.every_step()
    assert [s.key for s in every] == [
        "microphone", "reader_audio", "documents", "accessibility",
        "screen_recording"]
    for one in every:
        assert one.granted() in (True, False, None)
        assert one.why and one.how and one.done and one.later
    permissions.steps(True, True, True)


def test_a_request_that_raises_a_dialog_is_made_on_the_gui_thread(
        run, monkeypatch):
    """Made from another thread, macOS's dialog opens behind."""
    import threading

    threads = []
    main = threading.current_thread()
    on_main = step("screen_recording", None)
    on_main.ask = lambda: threads.append(threading.current_thread() is main)
    on_main.on_main = True
    monkeypatch.setattr(permission_setup, "run_off_ui",
                        lambda *a, **k: pytest.fail("asked off the GUI thread"))
    result, _shown = run([on_main], wx.ID_OK)
    assert threads == [True] and result["done"] == ["screen_recording done."]


@pytest.mark.parametrize("offers, ends", [
    # Offered, then answered with Later: back once it has gone.
    ([False, True, True, False], True),
    # Offered and still up, as when Quit and Reopen is about to end Claudio.
    ([True, True, True, True], False),
    # Never offered: back once the offer has had time to appear.
    ([False] * 30, True),
])
def test_claudio_stays_back_while_macos_offers_to_quit(monkeypatch, offers,
                                                       ends):
    """Coming forward over macOS's offer to quit Claudio puts Claudio's next
    dialog over it, and its Quit and Reopen then quits that one."""
    from types import SimpleNamespace

    clock = [0.0]
    later = []
    monkeypatch.setattr(permission_setup.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(permission_setup.wx, "CallLater",
                        lambda _ms, work, *args: later.append(
                            lambda: work(*args)))
    monkeypatch.setattr(permission_setup, "run_off_ui",
                        lambda work, done, failed=None, **_kw: done(work()))
    answers = iter(offers)
    came = []
    dialog = SimpleNamespace(
        _step=SimpleNamespace(key="screen_recording",
                              quit_offered=lambda: next(answers, True)),
        _come_back=lambda: came.append(True), _holding=None)
    dialog._hold_back = lambda since, seen: (
        permission_setup.WaitDialog._hold_back(dialog, since, seen))
    dialog._hold_back(0.0, False)
    for _ in range(len(offers)):
        if not later:
            break
        clock[0] += 0.25
        later.pop(0)()
    assert bool(came) is ends


@pytest.mark.parametrize("open_before, closed", [(False, True), (True, False)])
def test_system_settings_is_closed_only_when_the_steps_opened_it(
        run, monkeypatch, open_before, closed):
    import permissions

    shut = []
    monkeypatch.setattr(permissions, "settings_open", lambda: open_before)
    monkeypatch.setattr(permissions, "close_settings",
                        lambda: shut.append(True))
    run([step("accessibility", in_settings=True)], wx.ID_OK, wx.ID_OK)
    assert bool(shut) is closed


@pytest.mark.parametrize("prompt_at, opened", [
    # The system's prompt came: the page is left to it.
    (0.5, 0),
    # Nothing came, as for a second request in one process: the page opens,
    # once.
    (None, 1),
])
def test_the_settings_page_opens_when_no_prompt_comes(monkeypatch, prompt_at,
                                                      opened):
    from types import SimpleNamespace

    clock = [0.0]
    later = []
    monkeypatch.setattr(permission_setup.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(permission_setup.wx, "CallLater",
                        lambda _ms, work, *args: later.append(
                            lambda: work(*args)))
    monkeypatch.setattr(
        permission_setup.foreground, "bring_new_forward",
        lambda _before: prompt_at is not None and clock[0] >= prompt_at)
    pages = []
    dialog = SimpleNamespace(
        _step=SimpleNamespace(key="screen_recording",
                              open_settings=lambda: pages.append(True)),
        _fronting=None)
    dialog._front_prompt = lambda *args: (
        permission_setup.WaitDialog._front_prompt(dialog, *args))
    dialog._front_prompt(None, 0.0)
    while later:
        clock[0] += 0.25
        later.pop(0)()
    assert len(pages) == opened
