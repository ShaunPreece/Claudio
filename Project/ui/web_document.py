"""A help document on a Mac: the markdown as a web page (`chat.html.document`)
in a TextDialog whose text box is swapped for a web view, as the conversation
is (`ui.web_transcript`). VoiceOver moves through the page's own headings,
lists and tables, and keeps its place when focus leaves and comes back,
where a text view is read from the top whenever focus enters it.

The web view is the dialog's first tab stop, so the dialog's activation
focuses it, as TextDialog's text box is: nothing here calls SetFocus. A link
opens in the user's browser; the page itself never navigates.
"""

import html

import wx
import wx.html2

from chat import html as chat_html
from chat import markdown
from ui import dark_mode
from ui.browser import open_in_browser
from ui.text_dialog import TextDialog
from ui.transcript_base import PALETTES


_PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>%(title)s</title>
<style>
body { font: -apple-system-body; margin: 12px;
       background: %(bg)s; color: %(text)s; }
h1 { font-size: 1.4em; }
h2 { font-size: 1.2em; margin-top: 1.4em; }
h3, h4, h5, h6 { font-size: 1em; }
pre { white-space: pre-wrap; background: %(field)s; padding: 8px; }
a { color: %(you)s; }
table { border-collapse: collapse; }
th, td { border: 1px solid %(meta)s; padding: 2px 6px; text-align: left; }
</style></head>
<body>%(body)s</body></html>"""


def _css_colour(rgb):
    return "#%02x%02x%02x" % rgb


def page(title, text, theme):
    """The whole page for markdown `text`, coloured for `theme`."""
    palette = PALETTES[theme if theme in PALETTES else "light"]
    colours = {name: _css_colour(rgb) for name, rgb in palette.items()}
    return _PAGE % {**colours, "title": html.escape(title),
                    "body": chat_html.document(text)}


class WebDocumentDialog(TextDialog):
    def __init__(self, parent, title, heading, label, text, size):
        super().__init__(parent, title, heading, label, "", size)
        # Kept for what reads the structure without the page (the tests).
        self.document = markdown.render(text)
        self.view = wx.html2.WebView.New(self.panel)
        self.view.SetName(label.replace("&", "").rstrip(":"))
        self.sizer.Replace(self.text, self.view)
        # Made after the buttons, so moved back to where the text box was:
        # the first tab stop.
        self.view.MoveAfterInTabOrder(self.text)
        self.text.Destroy()
        self.text = None
        self.view.Bind(wx.html2.EVT_WEBVIEW_NAVIGATING, self._on_navigating)
        self.view.Bind(wx.html2.EVT_WEBVIEW_NEWWINDOW,
                       lambda event: open_in_browser(event.GetURL()))
        theme = "dark" if dark_mode.is_dark() else "light"
        self.view.SetPage(page(title, text, theme), "")
        self.panel.Layout()

    def _on_navigating(self, event):
        url = event.GetURL()
        if url.startswith("about:"):
            # The page itself, from SetPage.
            return
        event.Veto()
        open_in_browser(url)
