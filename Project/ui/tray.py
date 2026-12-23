"""The notification area icon for the background Claudio, there for as long as
the process runs (`BackgroundHost.apply`), whether it holds the Project
Launcher, the Assistant, or only the voice key.

The tooltip is the icon's name to a screen reader, so it says what the
process is running (`BackgroundHost.tooltip`): an icon that stays after every
window has closed is otherwise taken for the Assistant, the one thing on its
menu a user recognises.

Keyboard: Windows+B reaches the notification area. Enter on the icon acts on
the first menu item. The context menu key or Shift+F10 opens the menu: the
Project Launcher's status while it runs, Open the Assistant always, then Exit.
The launcher's item is its status dialog rather than its window, which is
never worked in on the PC (`launcher_status_dialog`). Depending on how Windows
delivers the key, Enter can arrive as either click, so both act and the menu
leads with the same items.
"""

import sys

import wx
import wx.adv

import tray_image
from applog import log
from ui import dark_mode


ID_EXIT = wx.NewIdRef()
# One per item `tray_windows` can offer, bound once: binding in
# CreatePopupMenu would add another handler every time the menu opens.
ID_SHOW = (wx.NewIdRef(), wx.NewIdRef())

NAME = "Claudio in the background"


def _icon():
    """The running executable's own icon: Claudio.exe when installed, the
    Python interpreter from source. A stock icon if neither can be read."""
    try:
        # wx's own report of a failure is a modal error box, queued until the
        # next idle, and one still queued as the background quits crashes it
        # on a Mac, whose executables hold no icon. The failure is logged
        # here instead.
        with wx.LogNull():
            icon = wx.Icon(wx.IconLocation(sys.executable, 0))
        if icon.IsOk():
            return icon
        log(f"tray: no icon in {sys.executable}, so a stock one is used")
    except Exception as exc:
        log(f"tray: icon unreadable, so a stock one is used: {exc!r}")
    return wx.ArtProvider.GetIcon(wx.ART_INFORMATION, wx.ART_OTHER, (16, 16))


class TrayIcon(wx.adv.TaskBarIcon):
    def __init__(self, host, tooltip=NAME):
        """`host` is the background Claudio: it lists the windows to offer
        (`tray_windows`, label and action pairs) and ends the process
        (`exit`)."""
        super().__init__()
        self.host = host
        self._icon = _icon()
        self._tooltip = tooltip
        # wx makes the hidden frame that owns the menu in SetIcon and offers
        # no handle to it, so it is the one top-level window that is new.
        before = set(wx.GetTopLevelWindows())
        self.SetIcon(self._icon, tooltip)
        tray_image.dress(self)
        for window in set(wx.GetTopLevelWindows()) - before:
            dark_mode.theme_popup_menus(window)
        self.Bind(wx.adv.EVT_TASKBAR_LEFT_UP, self._on_click)
        self.Bind(wx.adv.EVT_TASKBAR_LEFT_DCLICK, self._on_click)
        for index, item_id in enumerate(ID_SHOW):
            self.Bind(wx.EVT_MENU, lambda _e, i=index: self._show(i),
                      id=item_id)
        self.Bind(wx.EVT_MENU, lambda _e: self.host.exit(), id=ID_EXIT)

    def CreatePopupMenu(self):
        menu = wx.Menu()
        for item_id, (label, _action) in zip(ID_SHOW,
                                             self.host.tray_windows()):
            menu.Append(item_id, label)
        menu.AppendSeparator()
        menu.Append(ID_EXIT, "E&xit Claudio in the background")
        return menu

    def set_tooltip(self, text):
        if text != self._tooltip:
            self._tooltip = text
            self.SetIcon(self._icon, text)
            tray_image.dress(self)

    def _on_click(self, _event=None):
        self._show(0)

    def _show(self, index):
        # Looked up when chosen: a window may have closed since the menu
        # opened.
        items = self.host.tray_windows()
        if index < len(items):
            # After the menu has closed: a window or a dialog opened while
            # Windows is still leaving menu mode is not read.
            wx.CallAfter(items[index][1])

    def notify(self, title, text):
        """A Windows notification, which a screen reader reads wherever focus
        is. The background windows are hidden, and a hidden window raises no
        speech."""
        try:
            self.ShowBalloon(title, text, 10000)
        except Exception as exc:
            log(f"tray: notification not shown: {exc}")
