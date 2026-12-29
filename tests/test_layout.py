"""Every window lays out with nothing cut off, off the edge, overlapping or
bigger than the screen (`layout.py`), at the scaling the suite runs at, on
this screen and on a small one.
`DevTools/layout_check.py` adds a second scaling and photographs."""

import pytest

from window_catalogue import windows


wx = pytest.importorskip("wx")

pytestmark = pytest.mark.usefixtures("no_focus")

from layout import lay_out, problems  # noqa: E402
from ui import window_chrome  # noqa: E402


WINDOWS = windows()

# The work area of a 1920 by 1080 screen at 175%, in DIPs, so a window too big
# for a laptop fails on a PC with a large screen too.
SMALL_SCREEN_DIP = (1097, 569)


def _small_screen(window):
    return wx.Rect(wx.Point(0, 0), window.FromDIP(wx.Size(*SMALL_SCREEN_DIP)))


# Bases no window is made from directly, and MainFrame, whose stand-in is
# window_catalogue.MainWindow.
_NOT_SHOWN_AS_IS = {"ThemedDialog", "TextDialog", "VoicedTextDialog",
                    "MarkdownDialog", "WebDocumentDialog", "MainFrame"}


def _window_classes():
    """Every dialog and frame class defined in Project/ui."""
    import importlib
    import inspect
    import pkgutil

    import ui

    found = set()
    for module_info in pkgutil.iter_modules(ui.__path__):
        module = importlib.import_module(f"ui.{module_info.name}")
        # By the class's own name: a module can bind a second name to a
        # class, as `markdown_dialog.DocumentDialog` does.
        for _name, cls in inspect.getmembers(module, inspect.isclass):
            if (cls.__module__ == module.__name__
                    and issubclass(cls, (wx.Dialog, wx.Frame))):
                found.add(cls.__name__)
    return found - _NOT_SHOWN_AS_IS


def test_every_window_is_in_the_catalogue(app):
    built = set()
    for _name, build in WINDOWS:
        window = build()
        built.add(type(window).__name__)
        window.Destroy()
    assert _window_classes() <= built


@pytest.mark.parametrize("small", [False, True],
                         ids=["this screen", "small screen"])
@pytest.mark.parametrize("name, build", WINDOWS,
                         ids=[name for name, _build in WINDOWS])
def test_nothing_is_cut_off_or_out_of_place(app, monkeypatch, name, build,
                                            small):
    if small:
        monkeypatch.setattr(window_chrome, "work_area", _small_screen)
    window = build()
    try:
        lay_out(window)
        assert problems(window) == []
    finally:
        window.Destroy()
