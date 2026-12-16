"""Exercise a Self Drive run end to end without an engine or a window.

What this proves: the order is enforced in code. Every action narrates first,
waits for the gate, and records a step, and nothing reaches the channel unless
the user said to continue. The rehearsal channel performs nothing, so this is
safe to run on a working machine.

It needs a person, because the point is the dialog: four steps are put to
you, and you answer Continue, Skip, Take over and Stop drive, in that order.
The dialogs are the app's own (`ui/drive_dialog.py`), and the presence
watcher is the real one, so a drive that cannot watch refuses here too.

    .venv\\Scripts\\python.exe DevTools\\selfdrive_run_check.py
"""

import os
import sys
import threading


sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "Project"))

import wx

from selfdrive import choices, system
from selfdrive import narrator as narration
from selfdrive import run as runs
from selfdrive.narrator import Aborted
from ui.drive_dialog import DriveWindow


def main():
    app = wx.App()
    # Never shown. wx's main loop returns at once while no window exists,
    # which would end the check before its first dialog.
    keeper = wx.Frame(None)
    result = []

    def check():
        try:
            result.append(run_check())
        finally:
            wx.CallAfter(keeper.Destroy)
            wx.CallAfter(app.ExitMainLoop)

    threading.Thread(target=check, name="run-check", daemon=True).start()
    app.MainLoop()
    return result[0] if result else 1


def run_check():
    speaker = narration.Narrator()
    print(f"Speech channel: {speaker.channel_name}")

    channel = system.RehearsalChannel()
    targets = channel.list_targets()
    print(f"{len(targets)} drivable windows found. First few:")
    for target in targets[:5]:
        print(f"  {target.key}: {target.name}")
    if not targets:
        print("FAIL: no windows found, so the read half of the channel is broken.")
        return 1

    def took_over(question):
        print(f"  take over asked about: {question}")
        return "use the other button"

    # Stands in for the engine's interrupt. What matters is that it fires at the
    # moment Stop is chosen, not when the next action is asked for: in the
    # app it is what cancels the turn already in flight.
    interrupts = []

    run = runs.Run(
        speaker,
        channel,
        "a check of the Self Drive loop",
        mode=choices.STEP_BY_STEP,
        on_step=lambda s: print(f"  step: {s.outcome}: {s.description} ({s.detail})"),
        on_take_over=took_over,
        on_abort=lambda: interrupts.append(True),
        window=DriveWindow(),
    )
    run.target = targets[0]

    outcomes = []
    # False unless the abort branch proves otherwise, so a run where Stop was
    # never chosen fails rather than skipping the check silently.
    reads_refused = False
    try:
        run.begin()
        for prompt in (
            "First step. Press continue.",
            "Second step. Press skip.",
            "Third step. Press take over.",
            "Fourth step. Press stop drive.",
        ):
            # A skip or a take-over makes the run refuse every later step
            # until the target is read again, which is what Claude does next.
            run.looked()
            step = run.act(
                prompt, lambda: channel.click(run.target, 10, 10)
            )
            outcomes.append(step["outcome"])
        run.end()
    except Aborted:
        outcomes.append("aborted")
        # BEFORE end(), which drops the gate and makes aborted() False again.
        # A read has no gate in front of it, so only this check stops the model
        # asking for a picture after the user has stopped the run, and a
        # picture is the slowest thing here.
        try:
            run.look(lambda: "a read that should never happen")
            reads_refused = False
        except Aborted:
            reads_refused = True
        run.end(Aborted, Aborted("check"), None)

    print(f"\nOutcomes: {outcomes}")
    expected = ["done", "skipped", "taken over", "aborted"]
    ok = outcomes == expected
    print(f"Expected: {expected}")
    print(f"Read after abort refused: {reads_refused} (expected True).")
    print(f"Turn interrupted {len(interrupts)} time(s) (expected 1).")
    ok = ok and reads_refused and len(interrupts) == 1
    # The negative control, and it is the one that matters: a skipped and an
    # aborted step must have reached the channel ZERO times. A loop that
    # announces correctly while still acting would pass every other check here.
    # Clicks only: a take-over also records a "focus", which is the target
    # being put back in front afterwards, not the step being performed.
    performed = sum(1 for action, *_ in channel.performed if action == "click")
    print(f"Channel was asked to click {performed} times (expected 1, the continued one).")
    ok = ok and performed == 1
    print("PASS" if ok else "FAIL")
    speaker.shutdown()
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
