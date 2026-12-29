"""Every window's layout at two scalings, measured and photographed, on a
hidden desktop so nothing takes focus.

    .venv\\Scripts\\python.exe DevTools\\layout_check.py [--no-pictures]

The windows are `tests/window_catalogue.py`'s and the checks are
`tests/layout.py`'s, the same ones `tests/test_layout.py` runs. This adds
what the suite cannot: the display's own scaling AND 100%, which a process
gets by not declaring itself DPI aware, and a photograph of every window in
light and dark, for the look a measurement cannot give. The problems are
printed, one per line, and the exit code is 1 if there are any.

Pictures go to %TEMP%\\claudio-layout\\<scaling>-<theme>\\, replaced on each
run.
"""

import os
import shutil
import sys
import tempfile


HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FOLDER = os.path.join(tempfile.gettempdir(), "claudio-layout")
SCALINGS = ("display", "100")
THEMES = ("light", "dark")
# Long enough for a window to finish drawing after it is shown; less leaves
# some of them part drawn in the photograph.
DRAW_MS = 500


def main():
    args = sys.argv[1:]
    if "--inside" in args:
        return inside(args[args.index("--inside") + 1:])
    sys.path.insert(0, HERE)
    from run_silent_tests import PYTHON, run_hidden

    shutil.rmtree(FOLDER, ignore_errors=True)
    pictures = "--no-pictures" not in args
    found = []
    for scaling in SCALINGS:
        # Layout is the same in either theme, so only the first is measured.
        for theme in THEMES if pictures else THEMES[:1]:
            code, output = run_hidden(
                [PYTHON, os.path.abspath(__file__), "--inside", scaling, theme,
                 "measure" if theme == THEMES[0] else "",
                 "photograph" if pictures else ""])
            for line in output.splitlines():
                if line.startswith("PROBLEM "):
                    found.append(f"At {_scaling_name(scaling)}: {line[8:]}")
                elif line.strip():
                    print(line)
            if code != 0:
                found.append(f"At {_scaling_name(scaling)}: the {theme} run "
                             f"ended with exit code {code}.")
    for line in found:
        print(line)
    print(f"{len(found)} problems." if found else "No problems.")
    if pictures:
        print("Pictures in", FOLDER)
    return 1 if found else 0


def inside(args):
    scaling, theme = args[0], args[1]
    sys.path[:0] = [os.path.join(ROOT, "Project"), os.path.join(ROOT, "tests")]
    import wx

    import display_scaling
    from ui import dark_mode, window_chrome

    if scaling == "display":
        display_scaling.declare()
    app = wx.App()
    # Kept running between windows: by default the loop ends when no window
    # is left, which is the moment between one window and the next.
    app.SetExitOnFrameDelete(False)
    window_chrome.use_light_native_controls(app)
    dark_mode.set_theme(theme)

    from _window_photo import photograph
    from layout import lay_out, problems
    from window_catalogue import MainWindow, windows

    MainWindow._theme = theme
    if "photograph" not in args:
        _measure(windows(), lay_out, problems)
        return 0

    folder = os.path.join(FOLDER, f"{scaling}-{theme}")
    os.makedirs(folder, exist_ok=True)
    queue = list(windows())

    def next_window():
        window = None
        while window is None:
            if not queue:
                app.ExitMainLoop()
                return
            name, build = queue.pop(0)
            window = _built(name, build, lay_out)
        if "measure" in args:
            _report(problems(window))
        window.Show()
        wx.CallLater(DRAW_MS, finish, window, name)

    def finish(window, name):
        if not photograph(window, os.path.join(folder, _file_name(name))):
            _report([f"{name}: PrintWindow failed, so its picture is blank"])
        window.Destroy()
        wx.CallAfter(next_window)

    # The first window is open before the loop starts: a loop started with no
    # window open returns at once.
    next_window()
    app.MainLoop()
    return 0


def _measure(windows, lay_out, problems):
    """Report every window's layout problems. Needs no event loop: a hidden
    window is laid out as it is built."""
    for name, build in windows:
        window = _built(name, build, lay_out)
        if window is not None:
            _report(problems(window))
            window.Destroy()


def _built(name, build, lay_out):
    """The window `build` makes, laid out, or None after reporting why it
    could not be built, so the windows after it are still checked."""
    window = None
    try:
        window = build()
        lay_out(window)
    # Whatever stops a window being built is reported as its problem.
    except Exception as exc:  # noqa: BLE001
        _report([f"{name} could not be built: {exc!r}"])
        if window is not None:
            window.Destroy()
        return None
    return window


def _report(found):
    for problem in found:
        print("PROBLEM " + problem)


def _file_name(name):
    return "".join(c if c.isalnum() else "_" for c in name).strip("_") + ".png"


def _scaling_name(scaling):
    return "the display's scaling" if scaling == "display" else "100%"


if __name__ == "__main__":
    sys.exit(main())
