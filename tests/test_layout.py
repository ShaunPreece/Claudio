"""Every window lays out with nothing cut off, off the edge, overlapping or
bigger than the screen (`layout.py`), at the scaling the suite runs at.
`DevTools/layout_check.py` adds a second scaling and photographs."""

import pytest

from window_catalogue import windows


wx = pytest.importorskip("wx")

pytestmark = pytest.mark.usefixtures("no_focus")

from layout import problems  # noqa: E402


WINDOWS = windows()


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


@pytest.mark.parametrize("name, build", WINDOWS,
                         ids=[name for name, _build in WINDOWS])
def test_nothing_is_cut_off_or_out_of_place(app, name, build):
    window = build()
    try:
        window.Layout()
        assert problems(window) == []
    finally:
        window.Destroy()
