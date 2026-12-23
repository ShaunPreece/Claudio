"""The icon files ProjectBuilds/make_icons.py draws are committed, since a
Windows build cannot run it, and are the sizes their users expect."""

import struct
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent


def _png_size(path):
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n"
    return struct.unpack(">II", data[16:24])


def test_the_menu_bar_pictures_are_18_points_at_both_scales():
    icons = ROOT / "Project" / "mac" / "icons"
    assert _png_size(icons / "menu_bar.png") == (18, 18)
    assert _png_size(icons / "menu_bar@2x.png") == (36, 36)


def test_the_windows_icon_holds_every_size_up_to_256():
    data = (ROOT / "ProjectAssets" / "icons" / "Claudio.ico").read_bytes()
    _reserved, kind, count = struct.unpack("<HHH", data[:6])
    sides = [data[6 + 16 * i] or 256 for i in range(count)]
    assert kind == 1 and sides == [16, 24, 32, 48, 64, 128, 256]


def test_the_mac_icon_is_an_icns():
    assert (ROOT / "ProjectAssets" / "icons" / "Claudio.icns").read_bytes()[:4] == b"icns"
