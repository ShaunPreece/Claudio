"""Runs of styled text as one RTF document, for Windows' rich edit to load in a
single EM_SETTEXTEX (`win.chat_control`).

Every style is written into the document. Styling range by range once the text
is loaded costs about 0.4 ms a call and grows worse than linearly while the
control is shown: bold speaker lines alone took 1.2 seconds for 881 messages.

The document is pure ASCII, everything else written as \\uN, so it can be
passed with the ANSI code page whatever the system's is. Each \\par, \\tab and
\\uN is one rich edit position, which is what keeps `markdown.units` true of
the loaded text.
"""

import re

from chat.markdown import BOLD, CODE, ITALIC, PLAIN, speaker_line


MONO_FACE = "Consolas"

# The colours a document is given, in colour table order: body text, then the
# tone of each kind of speaker line (`model.line_style`).
TONES = ("text", "claude", "you", "meta", "error")

_CODES = str.maketrans({"\\": r"\\", "{": r"\{", "}": r"\}",
                        "\n": r"\par ", "\t": r"\tab "})

_STYLES = {PLAIN: "", BOLD: r"\b ", ITALIC: r"\i ", CODE: r"\f1 "}


def _unicode(match):
    # \uN takes a signed 16-bit number, so a character past the BMP goes as
    # its surrogate pair. The ? is the fallback a non-Unicode reader shows.
    data = match.group().encode("utf-16-le", "surrogatepass")
    return "".join(rf"\u{int.from_bytes(data[i:i + 2], 'little', signed=True)}?"
                   for i in range(0, len(data), 2))


def escape(text):
    return re.sub(r"[^\x00-\x7f]+", _unicode, text.translate(_CODES))


def document(runs, face, points, colours=None):
    """`runs` of (text, style) as a whole document in `face` at `points`.

    `colours` maps each of TONES to (r, g, b). Without it the text takes the
    system colours, which are wrong on a dark background, and speaker lines
    are only bold."""
    styles = dict(_STYLES)
    table = lead = ""
    if colours:
        table = (r"{\colortbl;" + "".join(rf"\red{r}\green{g}\blue{b};"
                                          for r, g, b in map(colours.get, TONES)) + "}")
        lead = r"\cf1"
    for n, tone in enumerate(TONES, 1):
        styles[speaker_line(tone)] = rf"\b\cf{n} " if colours else r"\b "
    body = "".join("{" + styles[style] + escape(text) + "}" if styles[style]
                   else escape(text) for text, style in runs)
    return (r"{\rtf1\ansi\deff0{\fonttbl{\f0 " + escape(face) + r";}{\f1 "
            + MONO_FACE + r";}}" + table + r"\f0" + lead + r"\fs"
            + str(round(points * 2)) + " " + body + "}")
