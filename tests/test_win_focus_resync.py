"""The watch for stray foreground events says so when Windows refuses it:
without it a screen reader can go quiet after Alt+Tab, with nothing to show
why."""

from helpers import settle, windows_only


class _NoHook:
    """user32 as seen when SetWinEventHook is refused."""

    def SetWinEventHook(self, *_args):
        return None


@windows_only
def test_a_refused_hook_is_logged(monkeypatch):
    from win import focus_resync

    logged = []
    monkeypatch.setattr(focus_resync, "user32", _NoHook())
    monkeypatch.setattr(focus_resync, "_proc", None)
    monkeypatch.setattr(focus_resync, "log",
                        lambda line, name: logged.append(line))
    focus_resync.watch_stray_foreground(lambda: None)
    assert settle(lambda: logged)
    assert "not watched" in logged[0]
