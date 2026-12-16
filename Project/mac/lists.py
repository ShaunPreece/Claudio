"""macOS's list box and dropdown (`ui.lists`): wx's own. Windows' fault, a
selection made through the accessibility API that raises no event, has not
been seen here; if a VoiceOver or Voice Control trial finds a selection that
leaves a dialog on the old item, the fix belongs in these classes."""

import wx


class ListBox(wx.ListBox):
    pass


class Choice(wx.Choice):
    pass
