"""The background Claudio lets sign-out, shutdown and an installer close it."""

import pytest


wx = pytest.importorskip("wx")

import peers  # noqa: E402
from ui.background_host import BackgroundHost  # noqa: E402


@pytest.fixture
def host(app, monkeypatch):
    monkeypatch.setattr(peers, "on_reconfigure", lambda callback: None)
    # The tray icon's hidden frame comes first and closes freely; a background
    # MainFrame after it vetoes any close it may veto, to stay in the tray.
    tray_window = wx.Frame(None)
    window = wx.Frame(None)
    window.Bind(wx.EVT_CLOSE,
                lambda event: event.Veto() if event.CanVeto() else event.Skip())
    host = BackgroundHost()
    host.tray_window = tray_window
    yield host
    app.Unbind(wx.EVT_QUERY_END_SESSION)
    app.Unbind(wx.EVT_END_SESSION)
    for frame in (tray_window, window):
        if frame:
            frame.Destroy()
    # Deleted at idle time; left in the list they would be the next test's
    # top windows.
    app.Yield(True)


def _session_event(event_type):
    event = wx.CloseEvent(event_type)
    event.SetCanVeto(True)
    return event


def test_the_end_session_query_is_not_vetoed(app, host):
    event = _session_event(wx.wxEVT_QUERY_END_SESSION)
    app.ProcessEvent(event)
    assert not event.GetVeto()


def test_the_end_session_query_leaves_the_tray_in_place(app, host):
    app.ProcessEvent(_session_event(wx.wxEVT_QUERY_END_SESSION))
    # A closed frame leaves the list only when idle time deletes it.
    app.Yield(True)
    assert host.tray_window in wx.GetTopLevelWindows()


def test_the_session_end_exits_the_background(app, host):
    exits = []
    host.exit = lambda: exits.append(True)
    app.ProcessEvent(_session_event(wx.wxEVT_END_SESSION))
    assert exits == [True]
