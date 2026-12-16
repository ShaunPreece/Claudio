"""The Mac update's helper script (`mac.installer`), run for real on a
stand-in app in a temporary folder, with `open` replaced so nothing starts.
Making the disk image takes a few seconds."""

import shutil
import subprocess
import sys

import pytest


pytestmark = pytest.mark.skipif(
    sys.platform != "darwin" or not shutil.which("hdiutil"),
    reason="macOS's disk images")


def _app(folder, marker):
    contents = folder / "Claudio.app" / "Contents"
    (contents / "MacOS").mkdir(parents=True)
    (contents / "marker").write_text(marker)
    return folder / "Claudio.app"


@pytest.fixture
def run(tmp_path, monkeypatch):
    from mac import installer

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    opened = tmp_path / "opened"
    (bin_dir / "open").write_text(f'#!/bin/sh\necho "$*" >> "{opened}"\n')
    (bin_dir / "open").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}:/usr/bin:/bin:/usr/sbin:/sbin")
    installed = _app(tmp_path / "Applications", "old")

    def go(dmg):
        subprocess.run(["/bin/sh", "-c", installer._HELPER, "claudio-update",
                        str(dmg), str(installed), str(tmp_path / "log"),
                        "--folder", "/projects/x"], check=False, timeout=60)
        return ((installed / "Contents" / "marker").read_text(),
                opened.read_text() if opened.exists() else "")

    go.tmp = tmp_path
    return go


def test_the_new_app_is_swapped_in_and_reopened(run):
    _app(run.tmp / "image", "new")
    dmg = run.tmp / "update.dmg"
    subprocess.run(["hdiutil", "create", "-quiet", "-volname", "Claudio",
                    "-srcfolder", str(run.tmp / "image"), "-format", "UDZO",
                    str(dmg)], check=True)
    marker, opened = run(dmg)
    assert marker == "new"
    assert opened.endswith("Claudio.app --args --folder /projects/x\n")
    assert not (run.tmp / "Applications" / "Claudio.app.old").exists()


def test_a_bad_disk_image_leaves_the_old_app_and_reopens_it(run):
    dmg = run.tmp / "update.dmg"
    dmg.write_bytes(b"not a disk image")
    marker, opened = run(dmg)
    assert marker == "old"
    assert "--folder /projects/x" in opened
