"""Opening an address in the user's browser: only a web or mail address
reaches the system, whose handler would run a program from a path."""

import pytest

from ui import browser


@pytest.fixture
def opened(monkeypatch):
    urls = []
    monkeypatch.setattr(browser.webbrowser, "open",
                        lambda url: urls.append(url) or True)
    return urls


@pytest.mark.parametrize("url", [r"C:\Users\me\Downloads\setup.exe",
                                 "file:///C:/Windows/System32/calc.exe",
                                 r"\\server\share\setup.exe",
                                 "ms-settings:privacy"])
def test_anything_but_a_web_address_is_refused(opened, url):
    assert browser.open_in_browser(url) is False
    assert opened == []


@pytest.mark.parametrize("url", ["https://example.com/", "HTTP://example.com",
                                 "mailto:someone@example.com"])
def test_a_web_address_is_opened(opened, url):
    assert browser.open_in_browser(url) is True
    assert opened == [url]
