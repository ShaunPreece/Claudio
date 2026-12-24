"""updater.resolve_cli_exe, which every engine asks on a thread of its own."""

import threading

import updater


SHIM = r"C:\npm\claude.cmd"
REAL = r"C:\npm\claude.exe"


def test_a_second_caller_waits_for_the_first_ones_answer(monkeypatch):
    # The background Claudio starts two engines at once; while the first is
    # asking `claude doctor`, the second must not read "not installed".
    asking = threading.Event()
    answer = threading.Event()

    def doctor():
        asking.set()
        answer.wait(5)
        return REAL

    monkeypatch.setattr(updater.shutil, "which", lambda _name: SHIM)
    monkeypatch.setattr(updater, "_doctor_reported_path", doctor)
    updater.forget_detection()
    results = []

    def resolve():
        results.append(updater.resolve_cli_exe())

    first = threading.Thread(target=resolve)
    first.start()
    assert asking.wait(5)
    second = threading.Thread(target=resolve)
    second.start()
    second.join(0.2)
    answer.set()
    first.join(5)
    second.join(5)
    updater.forget_detection()
    assert results == [REAL, REAL]


def test_a_copy_removed_since_it_was_found_is_looked_for_again(
        monkeypatch, tmp_path):
    # Homebrew's copy uninstalled with the native one still there: a new
    # session must start on the native one without a restart.
    homebrew = tmp_path / "homebrew-claude"
    native = tmp_path / "native-claude"
    homebrew.write_text("")
    native.write_text("")
    first_on_path = {"now": str(homebrew)}
    monkeypatch.setattr(updater.shutil, "which",
                        lambda _name: first_on_path["now"])
    monkeypatch.setattr(updater, "looks_like_real_exe", lambda _path: True)
    updater.forget_detection()
    try:
        assert updater.resolve_cli_exe() == str(homebrew)
        homebrew.unlink()
        first_on_path["now"] = str(native)
        assert updater.resolve_cli_exe() == str(native)
    finally:
        updater.forget_detection()


def test_an_npm_launcher_finds_its_package_without_running_anything(
        monkeypatch, tmp_path):
    # `claude doctor` through cmd.exe can take most of a minute, or never
    # answer, on the machines that have an npm install.
    shim = tmp_path / "claude.cmd"
    shim.write_text("")
    real = (tmp_path / "node_modules" / "@anthropic-ai"
            / updater.NPM_PLATFORM_PACKAGES[0] / updater.CLI_FILE)
    real.parent.mkdir(parents=True)
    real.write_text("")
    monkeypatch.setattr(updater.shutil, "which", lambda _name: str(shim))
    monkeypatch.setattr(updater, "looks_like_real_exe",
                        lambda path: path == str(real))

    def no_doctor():
        raise AssertionError("claude doctor was run")

    monkeypatch.setattr(updater, "_doctor_reported_path", no_doctor)
    monkeypatch.setattr(updater, "_log_found", lambda *_a: None)
    updater.forget_detection()
    try:
        assert updater.resolve_cli_exe() == str(real)
    finally:
        updater.forget_detection()
