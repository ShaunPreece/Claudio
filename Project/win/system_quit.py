"""Windows' system quit (`system_quit`): a log out or shut down, which wx
reports as EVT_QUERY_END_SESSION."""

import wx


_bound = []


def watch(on_quit):
    def handler(_event):
        on_quit()

    stop()
    wx.GetApp().Bind(wx.EVT_QUERY_END_SESSION, handler)
    _bound.append(handler)


def stop():
    while _bound:
        wx.GetApp().Unbind(wx.EVT_QUERY_END_SESSION, handler=_bound.pop())
