"""A real page's live regions and notifications reach the listener, and `read`
gives the page's words.

Opens a window, but takes neither the foreground nor the mouse.
"""

import json
import os
import subprocess
import sys

import pytest


pytestmark = pytest.mark.desktop

_SCRIPT = os.path.join(os.path.dirname(__file__), "announcing_page.py")


@pytest.fixture(scope="module")
def page():
    done = subprocess.run([sys.executable, _SCRIPT], capture_output=True,
                          text=True, timeout=90)
    assert done.returncode == 0, done.stderr
    result = json.loads(done.stdout.strip().splitlines()[-1])
    assert "error" not in result, result["error"]
    return result


def test_live_regions_are_heard(page):
    assert "Status says saved" in page["heard"]
    assert "Assertive region text" in page["heard"]


def test_a_notification_is_heard(page):
    assert "Notified text" in page["heard"]


def test_read_gives_the_words_look_leaves_out(page):
    assert "Announcing page" in page["read"]
    assert "Status says saved" in page["read"]
