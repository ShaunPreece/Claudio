"""Messages as HTML, for the conversation on a Mac (a web view), where
VoiceOver navigates the page's own headings, lists, tables and code.

The words are the ones `chat.markdown.render` gives the Windows transcript,
from the same readers (`blocks` and `inline_parts`), so a reply reads alike on
both systems. What differs is structure: a list is a real list, a table a real
table, and a heading in a reply is bold text, so the message headings stay the
only headings.

Everything is escaped. A reply is model output, so no HTML in it reaches the
page, and a link is made only for `LINK_SCHEMES`.
"""

import html
import itertools

from chat.detail import DETAIL_LEVELS, TOOL_LINES
from chat.markdown import (
    LINK_SCHEMES,
    BlankLine,
    CodeBlock,
    CodeSpan,
    Emphasis,
    HeadingLine,
    ItemLine,
    LinkSpan,
    RuleLine,
    Strong,
    Table,
    TextLine,
    Words,
    blocks,
    clean,
    inline_parts,
)
from chat.model import MARKDOWN_KINDS, SPEAKERS, Message, Transcript, line_style


def _escape(text):
    return html.escape(text, quote=True)


def inline(text):
    """A line's inline markdown as HTML: code, links, bold and italic."""
    out = []
    for part in inline_parts(text):
        match part:
            case Words(text=words):
                out.append(_escape(words))
            case CodeSpan(text=code):
                out.append(f"<code>{_escape(code)}</code>")
            case LinkSpan(url=url, label=label):
                label = _escape(label)
                out.append(f'<a href="{_escape(url)}">{label}</a>'
                           if url.lower().startswith(LINK_SCHEMES) else label)
            case Strong(text=inner):
                out.append(f"<strong>{inline(inner)}</strong>")
            case Emphasis(text=inner):
                out.append(f"<em>{inline(inner)}</em>")
    return "".join(out)


class _Writer:
    """The HTML of one body, with its open paragraph and lists."""

    def __init__(self, copy_buttons=True):
        self.copy_buttons = copy_buttons
        self.out = []
        self.para = []
        # Open lists, innermost last, as (indent, tag). Each has an open <li>.
        self.lists = []
        self.codes = []

    def end_para(self):
        if self.para:
            self.out.append("<p>" + "<br>".join(self.para) + "</p>")
            self.para = []

    def end_lists(self, deeper_than=-1):
        """Close the lists indented more than `deeper_than`, all by default."""
        self.end_para()
        while self.lists and self.lists[-1][0] > deeper_than:
            self.out.append(f"</li></{self.lists.pop()[1]}>")

    def item(self, indent, tag, number, body):
        self.end_lists(indent)
        if self.lists and self.lists[-1][0] == indent and self.lists[-1][1] != tag:
            self.end_lists(indent - 1)
        if self.lists and self.lists[-1][0] == indent:
            self.out.append("</li>")
        else:
            self.out.append(f"<{tag}>")
            self.lists.append((indent, tag))
        value = f' value="{number}"' if tag == "ol" else ""
        self.out.append(f"<li{value}>{inline(body)}")

    def code(self, text):
        """A code block, with a Copy button when it has any text. The button
        carries the block's number in this body (`codes`), and is after the
        block rather than in it, where it would be copied and read as code."""
        self.end_para()
        if not text.strip() or not self.copy_buttons:
            self.out.append(f"<pre><code>{_escape(text)}</code></pre>")
            return
        block = len(self.codes)
        self.codes.append(text)
        lines = text.count("\n") + 1
        name = f"Copy code block, {lines} line{'' if lines == 1 else 's'}"
        self.out.append(f'<pre><code>{_escape(text)}</code></pre>'
                        f'<button type="button" class="copy" aria-label="{name}" '
                        f'data-code="{block}">Copy</button>')

    def html(self):
        self.end_lists()
        return "".join(self.out)


def document(text):
    """A help document's markdown as HTML: its headings are real headings,
    for VoiceOver to move between, and code has no Copy button, which posts
    to the conversation's page alone."""
    return body(text, headings=True)[0]


def body(text, headings=False):
    """A reply's markdown as (HTML, the text of each code block in order).
    `headings`: a heading line is a heading of its level, not bold text.

    The blocks are `chat.markdown.blocks`, which `render` draws too. A list
    runs until an unindented line that is not an item, so blank lines between
    items and an item's indented lines or code stay in it. Lines of a
    paragraph keep their breaks, as the Windows transcript shows them."""
    out = _Writer(copy_buttons=not headings)
    for block in blocks(text):
        match block:
            case CodeBlock(indent=indent):
                if not indent:
                    out.end_lists()
                out.code(block.text)
            case BlankLine():
                out.end_para()
            case Table(headers=headers, rows=rows):
                out.end_lists()
                head = "".join(f'<th scope="col">{inline(h)}</th>' for h in headers)
                cells = "".join("<tr>" + "".join(f"<td>{inline(c)}</td>" for c in row)
                                + "</tr>" for row in rows)
                out.out.append(f"<table><thead><tr>{head}</tr></thead>"
                               f"<tbody>{cells}</tbody></table>")
            case RuleLine():
                out.end_para()
            case HeadingLine(level=level, text=words) if headings:
                out.end_lists()
                out.out.append(f"<h{level}>{inline(words)}</h{level}>")
            case HeadingLine(text=words):
                out.end_lists()
                out.out.append(f'<p class="heading"><strong>{inline(words)}</strong></p>')
            case ItemLine(indent=indent, number=number, body=body):
                if number is None:
                    out.item(len(indent), "ul", None, body)
                else:
                    out.item(len(indent), "ol", number[:-1], body)
            case TextLine(text=line) if out.lists and line[0].isspace():
                # An item's own further line.
                out.out.append("<br>" + inline(line.strip()))
            case TextLine(text=line):
                if out.lists:
                    out.end_lists()
                out.para.append(inline(line))
    return out.html(), out.codes


def _plain(text):
    """A message shown as written: the page keeps its line breaks and
    spacing (`pre-wrap`)."""
    return f'<div class="plain">{_escape(clean(text))}</div>'


def message(msg, index):
    """`msg` (`chat.model.Message`) as (HTML, its code blocks' text).

    A div, never `article`, which VoiceOver announces on every message. Its
    heading is at the message's level, so VoiceOver's heading keys stop where
    the Windows letter keys do. A tool result also carries its one-line form,
    which the TOOL_LINES detail level shows instead (`visibility_css`)."""
    if msg.kind in MARKDOWN_KINDS:
        content, codes = body(msg.text)
    else:
        content, codes = _plain(msg.text), []
    tone = line_style(msg.kind).removeprefix("line:")
    level = msg.level
    parts = [f'<div class="message k-{msg.kind}" id="m{index}">',
             f'<h{level} tabindex="-1" class="t-{tone}">{_escape(msg.display)}</h{level}>',
             f'<div class="full">{content}</div>']
    if msg.brief is not None:
        parts.append(f'<div class="brief">{_plain(msg.brief.text)}</div>')
    parts.append("</div>")
    return "".join(parts), codes


def body_classes(detail, show_thinking):
    """The page body's classes, which `visibility_css` keys on."""
    return detail + (" thinking" if show_thinking else "")


def visibility_css():
    """CSS that hides what `chat.model.Transcript.visible` hides, at each
    detail level and Show thinking setting, generated from it so the two
    cannot disagree. `display: none` takes a message out of what VoiceOver
    reads, and changing the body's classes changes it without a redraw."""
    kinds = sorted({kind for _level, kind, _name in SPEAKERS.values()})
    model = Transcript()
    model.messages = [Message.make(f"probe {kind}", "") for kind in kinds]
    for msg, kind in zip(model.messages, kinds):
        msg.kind = kind
    rules = []
    for detail, thinking in itertools.product(DETAIL_LEVELS, (False, True)):
        model.detail, model.show_thinking = detail, thinking
        flag = ".thinking" if thinking else ":not(.thinking)"
        rules += [f"body.{detail}{flag} .k-{kind}"
                  for n, kind in enumerate(kinds) if not model.visible(n)]
    rules += [f"body:not(.{TOOL_LINES}) .brief",
              f"body.{TOOL_LINES} .k-toolresult > .full"]
    return ",\n".join(rules) + " { display: none; }"
