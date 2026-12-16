"""A help document on a Mac: a web page with real headings, in a TextDialog
whose first tab stop is the page. Built hidden: nothing is shown and focus
does not move."""

import sys

import pytest

from chat import html as chat_html


wx = pytest.importorskip("wx")

pytestmark = pytest.mark.usefixtures("no_focus")

DOCUMENT = """\
# The guide

Some words and a [link](https://example.com).

## First section

- one
- two"""


def test_a_document_has_real_headings_and_lists():
    page = chat_html.document(DOCUMENT)
    assert page.startswith("<h1>The guide</h1>")
    assert "<h2>First section</h2>" in page
    assert "<ul><li>one</li><li>two</li></ul>" in page
    assert '<a href="https://example.com">link</a>' in page


def test_document_code_has_no_copy_button():
    assert "button" not in chat_html.document("```\nls\n```")


def test_a_reply_keeps_its_headings_as_bold_text():
    html, _codes = chat_html.body("## Not a message heading")
    assert "<h2>" not in html and "<strong>" in html


@pytest.mark.skipif(sys.platform != "darwin", reason="the Mac's dialog")
def test_the_page_is_the_first_tab_stop(app):
    from helpers import tab_stops
    from ui.web_document import WebDocumentDialog

    dlg = WebDocumentDialog(None, "A title", "A heading", "&Document:",
                            DOCUMENT, (500, 400))
    try:
        assert tab_stops(dlg)[0] is dlg.view
        assert dlg.view.GetName() == "Document"
        assert [h.text for h in dlg.document.headings][:2] == [
            "The guide", "First section"]
    finally:
        dlg.Destroy()


def test_the_guide_opens_in_the_web_page_on_a_mac():
    from ui.markdown_dialog import DocumentDialog

    expected = ("WebDocumentDialog" if sys.platform == "darwin"
                else "MarkdownDialog")
    assert DocumentDialog.__name__ == expected
