"""A reply's markdown as the text the transcript shows and a screen reader hears.

The result is runs of styled text, plus the links and code they hold. The text
of the runs IS the spoken reply, so what is heard and what is arrowed through
carry the same words: link text without its address, no backticks or fences,
and each code block between a label line and an end line.

Every position is a rich edit position, which is a UTF-16 code unit, so an
emoji counts two. Positions are counted with `units`, never `len`, or every
one after the first emoji drifts.
"""

import re
from dataclasses import dataclass, field


PLAIN, BOLD, ITALIC, CODE = "plain", "bold", "italic", "code"


def speaker_line(tone):
    """The style of a speaker line: bold, in its tone's colour (`rtf.TONES`)."""
    return "line:" + tone

# Schemes a link in a reply is allowed to open in the system browser. Anything
# else (file:, javascript:, a bare relative path) is ignored rather than
# guessed at: replies are model output, so this is the one place a link could
# ask the app to open something it should not.
LINK_SCHEMES = ("http://", "https://", "mailto:")

BULLET = "\u2022"
BLOCK_END = "End of code"


def units(text):
    """Length in rich edit positions."""
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


def block_label(lines):
    return f"Code, {lines} {'line' if lines == 1 else 'lines'}:"


@dataclass(frozen=True)
class Link:
    start: int
    end: int
    url: str
    text: str


@dataclass(frozen=True)
class Code:
    """An inline code span, or a fenced block. A block's range takes in its
    label and end lines, so the caret on either finds it."""
    start: int
    end: int
    text: str
    block: bool


@dataclass(frozen=True)
class Item:
    """A list item's line, from its bullet or number. `first` marks the item
    that starts a list, which is the one the L key stops at."""
    start: int
    end: int
    text: str
    first: bool


@dataclass(frozen=True)
class Heading:
    """A heading's line, `level` 1 for #, 2 for ## and so on."""
    start: int
    end: int
    text: str
    level: int


@dataclass
class Rendered:
    """Runs of (text, style), with positions counted from the first run."""
    runs: list = field(default_factory=list)
    links: list = field(default_factory=list)
    code: list = field(default_factory=list)
    items: list = field(default_factory=list)
    headings: list = field(default_factory=list)
    length: int = 0

    @property
    def text(self):
        return "".join(text for text, _style in self.runs)

    def between(self, start, end):
        """The text between two positions."""
        data = self.text.encode("utf-16-le", "surrogatepass")[start * 2:end * 2]
        return data.decode("utf-16-le", "surrogatepass")

    def write(self, text, style=PLAIN):
        if not text:
            return
        # Neighbouring runs of one style merge, which keeps the RTF short.
        if self.runs and self.runs[-1][1] == style:
            self.runs[-1] = (self.runs[-1][0] + text, style)
        else:
            self.runs.append((text, style))
        self.length += units(text)


# Control characters other than tab and newline (tool output carries terminal
# escapes) would reach the RTF as bytes rich edit drops, and every position
# after them would be off.
_CONTROLS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def clean(text):
    """`text` with every line ending a newline and no control characters but
    tab and newline."""
    return _CONTROLS.sub("", text.replace("\r\n", "\n").replace("\r", "\n"))


def render_plain(text):
    """A message shown as it was written, with no markdown."""
    out = Rendered()
    out.write(clean(text))
    return out


_FENCE = re.compile(r"^(\s*)(`{3,}|~{3,})")
_HEADING = re.compile(r"^ {0,3}(#{1,6})\s+(.*?)(?:\s+#+)?\s*$")
_RULE = re.compile(r"^ {0,3}([-*_])(?:\s*\1){2,}\s*$")
_BULLET = re.compile(r"^(\s*)[-*+]\s+(.*)$")
_NUMBERED = re.compile(r"^(\s*)(\d+[.)])\s+(.*)$")
_TABLE_RULE = re.compile(r"^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*$")

_INLINE = re.compile(
    r"`(?P<code>[^`]+)`"
    r"|\[(?P<label>[^\]]+)\]\((?P<url>(?:https?://|mailto:)[^)\s]+)\)"
    # A bare address, leaving out the punctuation that ends a sentence.
    r"|(?<![\w/])(?P<bare>https?://[^\s<>\"`]*[^\s<>\"`.,;:!?)\]'])"
    r"|\*\*(?P<strong>\S(?:.*?\S)?)\*\*"
    r"|(?<!\w)__(?P<strong2>\S(?:.*?\S)?)__(?!\w)"
    r"|\*(?P<em>[^\s*](?:[^*]*?[^\s*])?)\*"
    # Underscores need a word boundary either side, or snake_case loses them.
    r"|(?<!\w)_(?P<em2>[^\s_](?:[^_]*?[^\s_])?)_(?!\w)"
)


# ---- the parts of a line, which `_inline` and `chat.html.inline` both draw ----

@dataclass(frozen=True)
class Words:
    text: str


@dataclass(frozen=True)
class CodeSpan:
    text: str


@dataclass(frozen=True)
class LinkSpan:
    """`label` is the link's words alone, or the address for a bare one."""
    url: str
    label: str


@dataclass(frozen=True)
class Strong:
    """`text` is markdown, for walking again."""
    text: str


@dataclass(frozen=True)
class Emphasis:
    """`text` is markdown, for walking again."""
    text: str


def inline_parts(text):
    """A line's inline markdown as Words, CodeSpan, LinkSpan, Strong and
    Emphasis, in order."""
    last = 0
    for m in _INLINE.finditer(text):
        if m.start() > last:
            yield Words(text[last:m.start()])
        last = m.end()
        if m["code"] is not None:
            yield CodeSpan(m["code"])
        elif m["url"] is not None:
            yield LinkSpan(m["url"], _flat(m["label"]))
        elif m["bare"] is not None:
            yield LinkSpan(m["bare"], m["bare"])
        elif m["strong"] is not None or m["strong2"] is not None:
            yield Strong(m["strong"] or m["strong2"])
        else:
            yield Emphasis(m["em"] or m["em2"])
    if last < len(text):
        yield Words(text[last:])


def _inline(out, text, style=PLAIN):
    for part in inline_parts(text):
        match part:
            case Words(text=words):
                out.write(words, style)
            case CodeSpan(text=code):
                start = out.length
                out.write(code, CODE)
                if code.strip():
                    out.code.append(Code(start, out.length, code, False))
            case LinkSpan(url=url, label=label):
                start = out.length
                out.write(label, style)
                out.links.append(Link(start, out.length, url, label))
            case Strong(text=inner):
                _inline(out, inner, BOLD)
            case Emphasis(text=inner):
                _inline(out, inner, BOLD if style == BOLD else ITALIC)


def _flat(text):
    """Inline markdown as its words alone, for a link's text."""
    out = Rendered()
    _inline(out, text)
    return out.text


def heading(line):
    """A heading line's (level, text), level 1 for #, or None."""
    m = _HEADING.match(line)
    return (len(m.group(1)), m.group(2)) if m else None


def _cells(line):
    row = line.strip()
    if row.startswith("|"):
        row = row[1:]
    if row.endswith("|") and not row.endswith("\\|"):
        row = row[:-1]
    return [cell.strip().replace("\\|", "|") for cell in re.split(r"(?<!\\)\|", row)]


def table_header(line, rule):
    """The header cells when `line` and the `rule` line under it open a table,
    else None.

    As in GFM, the rule must have as many cells as the header. A bare `---`
    is one cell, so a prose line holding a pipe stays prose above it."""
    if "|" not in line or not _TABLE_RULE.match(rule):
        return None
    headers = _cells(line)
    return headers if len(_cells(rule)) == len(headers) else None


def table_rows(lines, i):
    """The cells of each table body row from `lines[i]` on, and the index of
    the line after them."""
    rows = []
    while i < len(lines) and "|" in lines[i] and lines[i].strip():
        rows.append(_cells(lines[i]))
        i += 1
    return rows, i


def _labelled(headers, rows):
    """Each row as the (header, cell) pairs that have a cell. A table with no
    rows is its headers alone, which are then its only words."""
    if not rows:
        return [[("", header) for header in headers if header]]
    return [[(headers[n] if n < len(headers) else "", cell)
             for n, cell in enumerate(row) if cell] for row in rows]


def _closes(line, fence):
    stripped = line.strip()
    return (len(stripped) >= len(fence) and stripped[0] == fence[0]
            and stripped == stripped[0] * len(stripped))


def _dedent(line, indent):
    """`line` less up to `indent` leading spaces, the fence's own indent."""
    spaces = len(line) - len(line.lstrip(" "))
    return line[min(spaces, indent):]


# ---- the blocks of a reply, which `render` and `chat.html.body` both draw ----

@dataclass(frozen=True)
class CodeBlock:
    """A fenced block's lines, less the fence's own indent, which `indent`
    keeps: an indented fence belongs to the list item above it."""
    indent: int
    lines: tuple

    @property
    def text(self):
        return "\n".join(self.lines)


@dataclass(frozen=True)
class Table:
    headers: list
    rows: list


@dataclass(frozen=True)
class RuleLine:
    pass


@dataclass(frozen=True)
class BlankLine:
    pass


@dataclass(frozen=True)
class HeadingLine:
    level: int
    text: str


@dataclass(frozen=True)
class ItemLine:
    """A list item: `indent` its leading whitespace, `number` its "1." or
    "1)", or None for a bullet."""
    indent: str
    number: str | None
    body: str


@dataclass(frozen=True)
class TextLine:
    """Any other line, with its leading whitespace, which tells an item's
    further line from a line that ends the list."""
    text: str


def blocks(text):
    """A reply's markdown as CodeBlock, Table, RuleLine, BlankLine,
    HeadingLine, ItemLine and TextLine, in order. Lines other than code are
    stripped at the end."""
    lines = clean(text).split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        fence = _FENCE.match(line)
        if fence:
            indent, mark = len(fence.group(1)), fence.group(2)
            body = []
            while i < len(lines) and not _closes(lines[i], mark):
                body.append(_dedent(lines[i], indent))
                i += 1
            i += 1
            yield CodeBlock(indent, tuple(body))
            continue
        line = line.rstrip()
        if not line.strip():
            yield BlankLine()
            continue
        headers = table_header(line, lines[i]) if i < len(lines) else None
        if headers is not None:
            rows, i = table_rows(lines, i + 1)
            yield Table(headers, rows)
            continue
        if _RULE.match(line):
            yield RuleLine()
            continue
        head = heading(line)
        if head:
            yield HeadingLine(*head)
            continue
        bullet = _BULLET.match(line)
        if bullet:
            yield ItemLine(bullet.group(1), None, bullet.group(2))
            continue
        numbered = _NUMBERED.match(line)
        if numbered:
            yield ItemLine(*numbered.groups())
            continue
        yield TextLine(line)


def render(text):
    """A reply's markdown as Rendered.

    Handled: fenced code, headings (a bold line), bullets (a bullet character),
    numbered lists (numbers kept), tables (each row as "header: value" lines),
    rules (dropped), bold, italic, inline code, links and bare addresses. Runs of
    blank lines become one, and there are none at either end.

    A list runs until an unindented line that is not an item: blank lines
    between items, and an item's indented lines or code, do not end it."""
    out = Rendered()
    started = False
    gap = False
    in_list = False

    def new_line():
        nonlocal started, gap
        if started:
            out.write("\n\n" if gap else "\n")
        started, gap = True, False

    for block in blocks(text):
        match block:
            case CodeBlock(indent=indent, lines=body):
                new_line()
                start = out.length
                out.write(block_label(len(body)) + "\n")
                if body:
                    out.write(block.text, CODE)
                    out.write("\n")
                out.write(BLOCK_END)
                if block.text.strip():
                    out.code.append(Code(start, out.length, block.text, True))
                in_list = in_list and indent > 0
            case BlankLine():
                gap = started
            case Table(headers=headers, rows=rows):
                in_list = False
                for number, row in enumerate(_labelled(headers, rows)):
                    gap = gap or number > 0
                    for header, cell in row:
                        new_line()
                        if header:
                            _inline(out, header)
                            out.write(": ")
                        _inline(out, cell)
            case RuleLine():
                pass
            case HeadingLine(level=level, text=words):
                new_line()
                in_list = False
                start = out.length
                _inline(out, words, BOLD)
                out.headings.append(Heading(start, out.length,
                                            out.between(start, out.length), level))
            case ItemLine(indent=indent, number=number, body=body):
                new_line()
                out.write(indent)
                start = out.length
                out.write(f"{number or BULLET} ")
                _inline(out, body)
                out.items.append(Item(start, out.length, out.between(start, out.length),
                                      not in_list))
                in_list = True
            case TextLine(text=line):
                new_line()
                in_list = in_list and line[0].isspace()
                _inline(out, line)
    return out
