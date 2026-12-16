"""A window whose whole surface is the conversation, as the app's main window is.

The checks that open dialogs over the conversation, or photograph it, build
their window from this. Import it after putting `Project` on the path.
"""

import wx

from ui.native_transcript import NativeTranscript


class TranscriptFrame(wx.Frame):
    """A frame filled by a real NativeTranscript whose Send and Stop do
    nothing. `self.panel` holds it and `self.view` is the transcript."""

    def __init__(self, title, theme, size=(900, 700)):
        super().__init__(None, title=title)
        self.SetSize(self.FromDIP(wx.Size(*size)))
        self.panel = wx.Panel(self)
        sizer = wx.BoxSizer(wx.VERTICAL)
        self.view = NativeTranscript(
            self.panel,
            on_send=lambda _t: None,
            on_stop=lambda *_a: None,
            theme=theme,
        )
        sizer.Add(self.view.widget, 1, wx.EXPAND)
        self.panel.SetSizer(sizer)
