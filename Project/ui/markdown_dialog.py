"""A TextDialog for a long document written in markdown: shown formatted in a
read-only rich text box (`chat_control`), with the conversation's quick navigation, so H moves from
heading to heading, I and L by list item and list, and Shift goes back.

The text box is the dialog's first tab stop, as TextDialog's text box is, so
TextDialog's focus rule holds here: nothing calls SetFocus.

A caret moved by code is read by Narrator itself and by nobody else, so the
line arrived at is raised as a notification unless Narrator reads moves
(`native_transcript.reader_rules`, the same rule as the conversation's).
"""

import sys

import wx

from chat import markdown
from chat.model import Transcript
from ui import announce, chat_control, dark_mode
from ui.native_transcript import reader_rules
from ui.text_dialog import VoicedTextDialog
from ui.transcript_base import PALETTES


# Each key's stops in a rendered document, as (position, line to say), and
# what is said when there are no more.
LETTERS = {
    "H": (lambda doc: [(h.start, h.text) for h in doc.headings],
          "No more headings"),
    "I": (lambda doc: [(i.start, i.text) for i in doc.items],
          "No more list items"),
    "L": (lambda doc: [(i.start, i.text) for i in doc.items if i.first],
          "No more lists"),
}


class MarkdownDialog(VoicedTextDialog):
    activity = "navigation"

    def __init__(self, parent, title, heading, label, text, size):
        super().__init__(parent, title, heading, label, "", size, rich=True)
        self.document = markdown.render(text)
        font = self.text.GetFont()
        palette = PALETTES["dark" if dark_mode.is_dark() else "light"]
        chat_control.replace(self.text, self.document.runs, font.GetFaceName(),
                             font.GetFractionalPointSize(), palette, [])
        self.text.SetInsertionPoint(0)
        self.text.Bind(wx.EVT_CHAR, self._on_char)

    def _on_char(self, event):
        key = event.GetKeyCode()
        letter = chr(key).upper() if 32 < key < 128 else ""
        if (letter in LETTERS and not (event.ControlDown() or event.AltDown())):
            self.jump(letter, -1 if event.ShiftDown() else 1)
        else:
            event.Skip()

    def jump(self, letter, direction):
        """Move the caret to the next of `letter`'s stops, or the previous
        when `direction` is negative, and have its line read."""
        find_stops, none_left = LETTERS[letter]
        stops = find_stops(self.document)
        here = self.text.GetSelection()[0]
        stop = (Transcript.next_stop(stops, here) if direction > 0
                else Transcript.previous_stop(stops, here))
        if stop is None:
            self.say(none_left, announce.MOST_RECENT)
            return
        pos, line = stop
        self.text.SetInsertionPoint(pos)
        self.text.ShowPosition(pos)
        narrator_reads_it, _line_on_entry = reader_rules()
        if not narrator_reads_it:
            # MOST_RECENT replaces a line not yet read, so holding H does not
            # queue every heading passed.
            self.say(line, announce.MOST_RECENT)


def _document_dialog():
    """The dialog a help document opens in: a web page on a Mac
    (`ui.web_document`), where VoiceOver reads a text view from the top
    whenever focus enters it; this one elsewhere."""
    if sys.platform == "darwin":
        from ui.web_document import WebDocumentDialog

        return WebDocumentDialog
    return MarkdownDialog


DocumentDialog = _document_dialog()
