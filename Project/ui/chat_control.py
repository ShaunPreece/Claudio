"""The conversation's read-only text control, as the platform draws styled
text in it (`native_transcript`).

Positions are UTF-16 code units on every platform (`chat.markdown.units`).
`runs` are (text, style) pairs, styles from `chat.markdown`; `colours` maps
each of `chat.rtf.TONES` to (r, g, b); `links` are the anchors, at absolute
positions, to make links of.

The platform supplies:
  - `prepare(chat)`: once, after the control is created.
  - `replace(chat, runs, face, points, colours, links)`: the whole text.
    The caller places the caret afterwards.
  - `append(chat, runs, face, points, colours, links)`: add at the end,
    leaving the selection where it was.
  - `text_at(chat, start, end)`: the text between two positions. wx's own
    GetRange counts code points on a Mac, where every other position is in
    UTF-16 units, so text after a character outside the BMP comes back
    shifted.
  - `running_readers()`: which of "narrator" and "jaws" are running, whose
    reading of this control `native_transcript.reader_rules` makes up for.
  - `empty_sent(box, fresh)`: empty the message box once its text is sent,
    without the screen reader reading the text out again, and return the box
    to use from then on. `fresh()` puts a new, empty message box, bound like
    the old one, in its place and returns it, for a system whose screen
    reader can only be kept quiet with a box it has never seen.
  - `first_responder(window)`: the name of what the system has given the
    keyboard to in `window`'s top-level window, for the focus log, or None
    where wx's own focus already says it.
"""

import sys


if sys.platform == "win32":
    from win.chat_control import (
        append,
        empty_sent,
        first_responder,
        prepare,
        replace,
        running_readers,
        text_at,
    )
elif sys.platform == "darwin":
    from mac.chat_control import (
        append,
        empty_sent,
        first_responder,
        prepare,
        replace,
        running_readers,
        text_at,
    )
else:
    raise ImportError(f"No conversation control for {sys.platform}: the "
                      "Windows one is win/chat_control.py")
