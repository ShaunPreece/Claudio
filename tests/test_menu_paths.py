"""Every menu path the Commands dialog sends people to is a real menu item,
with the shortcut it names. The paths are written by hand in
`slash_commands`, so a renamed item or a changed accelerator would otherwise
leave the dialog pointing at something that does not exist."""

from types import SimpleNamespace

import pytest


wx = pytest.importorskip("wx")

import slash_commands  # noqa: E402
from ui import main_frame  # noqa: E402
from ui.model_menus import ModelMenus  # noqa: E402
from ui.usage import Usage  # noqa: E402


class _Anything:
    """Every handler `_build_menu` binds, and every object it reads one from."""

    def __call__(self, *args, **kwargs):
        return None

    def __getattr__(self, name):
        return self


class MenuOnly(wx.Frame):
    """Enough of a MainFrame for `_build_menu`: the real usage and model
    menus beside it, and no Projects menu, which no path names."""

    def __init__(self):
        super().__init__(None)
        self.usage = Usage(self)
        self.models = ModelMenus(self)
        self.projects = SimpleNamespace(build=lambda menubar: None)

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        return _Anything()


def _paths(menu, trail):
    """Each item under `menu` as the dialog writes a path to it: the trail,
    the label without its mnemonic or trailing dots, then its shortcut."""
    for item in menu.GetMenuItems():
        if item.IsSeparator():
            continue
        label, _tab, accel = item.GetItemLabel().partition("\t")
        here = [*trail, wx.MenuItem.GetLabelText(label).rstrip(".")]
        yield ", ".join(here)
        if accel:
            yield ", ".join([*here, accel])
        if item.GetSubMenu():
            yield from _paths(item.GetSubMenu(), here)


@pytest.fixture
def real_paths(app, saved_settings):
    frame = MenuOnly()
    try:
        main_frame.MainFrame._build_menu(frame)
        bar = frame.GetMenuBar()
        found = set()
        for index in range(bar.GetMenuCount()):
            name = wx.MenuItem.GetLabelText(bar.GetMenuLabel(index))
            found |= set(_paths(bar.GetMenu(index), [f"{name} menu"]))
        yield found
    finally:
        frame.Destroy()


def test_every_menu_path_the_commands_dialog_names_is_real(real_paths):
    named = ({command.where for command in slash_commands.CLAUDIO_COMMANDS}
             | set(slash_commands.ALSO_IN_MENUS.values()))
    assert "Sessions menu, Rewind, Ctrl+Shift+Z" in real_paths
    assert named - real_paths == set()
