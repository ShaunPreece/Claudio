"""settings.json shared by several processes saving at once."""

import json
import os
import subprocess
import sys


PROJECT = os.path.join(os.path.dirname(__file__), "..", "Project")


def _redirected(tmp_path):
    """The environment that puts a child process's app data under
    `tmp_path`, and the Claudio folder it lands in: Windows reads
    LOCALAPPDATA, and a Mac the home folder."""
    env = dict(os.environ, LOCALAPPDATA=str(tmp_path), HOME=str(tmp_path))
    if sys.platform == "win32":
        return env, tmp_path / "Claudio"
    return env, tmp_path / "Library" / "Application Support" / "Claudio"

_SAVER = """
import sys
sys.path.insert(0, sys.argv[1])
import paths
for n in range(int(sys.argv[3])):
    paths.save_settings({f"{sys.argv[2]}-{n}": n})
"""


def test_two_processes_saving_at_once_lose_nothing(tmp_path):
    env, folder = _redirected(tmp_path)
    savers = [
        subprocess.Popen(
            [sys.executable, "-c", _SAVER, PROJECT, name, "200"], env=env)
        for name in ("first", "second")
    ]
    for saver in savers:
        assert saver.wait(timeout=120) == 0

    with open(folder / "settings.json", encoding="utf-8") as f:
        saved = json.load(f)
    expected = {f"{name}-{n}" for name in ("first", "second")
                for n in range(200)}
    assert expected <= set(saved)
    assert not (folder / "settings.json.unreadable").exists()
    assert not list(folder.glob("*.tmp"))



# The backup's replace fails once, as it does while another process is
# reading settings.json.
_BUSY_SAVER = """
import os, sys
sys.path.insert(0, sys.argv[1])
import paths
real, blocked = os.replace, []
def busy_once(src, dst):
    if dst.endswith(".unreadable") and not blocked:
        blocked.append(dst)
        raise PermissionError(32, "in use")
    real(src, dst)
os.replace = busy_once
paths.save_settings({"new": 1})
assert blocked
"""


def test_an_unreadable_file_is_kept_while_another_process_reads_it(tmp_path):
    # In a process of its own: conftest swaps the module's save for memory.
    env, folder = _redirected(tmp_path)
    folder.mkdir(parents=True)
    (folder / "settings.json").write_bytes(b'{"kept": tru')
    subprocess.run([sys.executable, "-c", _BUSY_SAVER, PROJECT], env=env,
                   check=True, timeout=60)

    assert (folder / "settings.json.unreadable").read_bytes() == b'{"kept": tru'
    with open(folder / "settings.json", encoding="utf-8") as f:
        assert json.load(f) == {"new": 1}
