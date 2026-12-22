"""A target that loses the front, with the drive not paused, is brought back by
the run itself (`Run._bring_target_back`): the user did not move it, as their
own key or click would have paused the drive first."""

import pytest
from helpers import bare_run

from win.selfdrive import native


pytestmark = pytest.mark.desktop


class _NotPaused:
    def paused(self):
        return False


def test_a_target_another_window_took_the_front_from_is_brought_back(
        open_window):
    target = open_window("activate")
    other = open_window("typing")
    other.focus()
    assert not native.in_front(target.hwnd)
    run = bare_run(target.channel, gate=_NotPaused(), target=target.target)
    assert run._target_moved_away() is None
    assert native.in_front(target.hwnd)
    [said] = run._narrator.said
    assert said.startswith(f"Back to {target.prefix}")
