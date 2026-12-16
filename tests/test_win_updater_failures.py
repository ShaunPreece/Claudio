"""A process list Windows will not give is logged, not taken for "no Claude
Code running" in silence: an update would then start over a running
claude.exe and fail on the locked file with nothing in the log."""

from helpers import windows_only


class _NoSnapshot:
    """kernel32 as seen when CreateToolhelp32Snapshot is refused."""

    def CreateToolhelp32Snapshot(self, _flags, _pid):
        return 0

    def OpenProcess(self, _access, _inherit, _pid):
        return 0


@windows_only
def test_a_refused_snapshot_is_logged(monkeypatch):
    from win import updater

    logged = []
    monkeypatch.setattr(updater, "_kernel32", _NoSnapshot())
    monkeypatch.setattr(updater, "_log", logged.append)
    assert updater.snapshot_processes() == []
    assert len(logged) == 1 and "no process snapshot" in logged[0]


@windows_only
def test_a_process_that_cannot_be_ended_is_logged(monkeypatch):
    from win import updater

    logged = []
    monkeypatch.setattr(updater, "_kernel32", _NoSnapshot())
    monkeypatch.setattr(updater, "_log", logged.append)
    updater.terminate_pids([1234, 5678])
    assert [line.split(" to end")[0] for line in logged] == [
        "could not open process 1234", "could not open process 5678"]
