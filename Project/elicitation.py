"""MCP elicitation: an MCP server asking the user for input partway through a
tool call. The CLI hands each request to the host as an `elicitation` control
request, in one of two modes:

  form  a flat form described by `requested_schema`, answered with the values
  url   a web page for the user to open, answered with consent alone

and the host answers `accept`, `decline` (an explicit no) or `cancel` (the
question dismissed). This module reads the schema into fields and checks the
user's answers against it; `ui/elicitation_dialog.py` draws them.

The MCP specification limits a form to primitive properties, so anything else
is offered as a plain text field rather than refused: the server's own check
of the answer is the final word.
"""

import datetime
import math
import re
from dataclasses import dataclass, field


ACCEPT = "accept"
DECLINE = "decline"
CANCEL = "cancel"

TEXT = "text"
NUMBER = "number"
INTEGER = "integer"
BOOLEAN = "boolean"
CHOICE = "choice"
MULTI = "multi"

# What each string format is called when an answer does not fit it.
_FORMAT_NAMES = {
    "email": "an email address",
    "uri": "a web address",
    "date": "a date, written year-month-day",
    "date-time": "a date and time",
}
_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_URI = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:\S+$")


@dataclass
class Field:
    """One property of a form-mode request."""

    key: str
    label: str
    kind: str
    required: bool = False
    description: str = ""
    default: object = None
    # (value, label) pairs, for CHOICE and MULTI.
    options: list = field(default_factory=list)
    minimum: float | None = None
    maximum: float | None = None
    min_length: int | None = None
    max_length: int | None = None
    min_items: int | None = None
    max_items: int | None = None
    format: str | None = None


@dataclass
class Problem:
    """An answer the form cannot send, and the field it concerns."""

    key: str
    message: str


@dataclass
class Request:
    """An elicitation control request, read."""

    server: str
    message: str
    mode: str = "form"
    url: str = ""
    title: str = ""
    display_name: str = ""
    description: str = ""
    fields: list = field(default_factory=list)


def read_request(body):
    """The `request` body of an elicitation control request, as a Request."""
    mode = body.get("mode") or "form"
    schema = body.get("requested_schema") or {}
    return Request(
        server=str(body.get("mcp_server_name") or ""),
        message=str(body.get("message") or ""),
        mode=mode,
        url=str(body.get("url") or ""),
        title=str(body.get("title") or ""),
        display_name=str(body.get("display_name") or ""),
        description=str(body.get("description") or ""),
        fields=(read_fields(schema, body.get("property_order"))
                if mode == "form" else []),
    )


def read_fields(schema, order=None):
    """The fields of a requested schema, in the order the server listed
    them. `order` is the CLI's `property_order`; without it, the schema's
    own key order."""
    properties = schema.get("properties") or {}
    if not isinstance(properties, dict):
        return []
    required = set(schema.get("required") or [])
    keys = [k for k in (order or []) if k in properties]
    keys += [k for k in properties if k not in keys]
    return [_read_field(k, properties[k] or {}, k in required) for k in keys]


def _options(spec):
    """(value, label) pairs from any of the spec's enum forms: `oneOf` or
    `anyOf` of const and title, or `enum` with the older `enumNames`."""
    for key in ("oneOf", "anyOf"):
        listed = spec.get(key)
        if isinstance(listed, list):
            return [(o.get("const"), str(o.get("title") or o.get("const")))
                    for o in listed if isinstance(o, dict) and "const" in o]
    values = spec.get("enum")
    if isinstance(values, list):
        names = spec.get("enumNames")
        if not (isinstance(names, list) and len(names) == len(values)):
            names = values
        return [(v, str(n)) for v, n in zip(values, names)]
    return []


def _read_field(key, spec, required):
    kind_name = spec.get("type")
    made = Field(key=key, label=str(spec.get("title") or key), kind=TEXT,
                 required=required,
                 description=str(spec.get("description") or ""),
                 default=spec.get("default"))
    options = _options(spec)
    if kind_name == "array":
        made.kind = MULTI
        made.options = _options(spec.get("items") or {})
        made.min_items = spec.get("minItems")
        made.max_items = spec.get("maxItems")
    elif options:
        made.kind = CHOICE
        made.options = options
    elif kind_name == "boolean":
        made.kind = BOOLEAN
    elif kind_name in ("number", "integer"):
        made.kind = INTEGER if kind_name == "integer" else NUMBER
        made.minimum = spec.get("minimum")
        made.maximum = spec.get("maximum")
    else:
        made.min_length = spec.get("minLength")
        made.max_length = spec.get("maxLength")
        made.format = spec.get("format")
    return made


def _number_text(value):
    """A bound as it is spoken: 6, not 6.0."""
    return str(int(value)) if float(value).is_integer() else str(value)


def hint(made):
    """What the label adds about the field's limits, or ""."""
    if made.kind in (NUMBER, INTEGER):
        whole = "a whole number" if made.kind == INTEGER else "a number"
        low, high = made.minimum, made.maximum
        if low is not None and high is not None:
            return f"{whole} from {_number_text(low)} to {_number_text(high)}"
        if low is not None:
            return f"{whole}, at least {_number_text(low)}"
        if high is not None:
            return f"{whole}, at most {_number_text(high)}"
        return whole
    if made.kind == TEXT and made.format in _FORMAT_NAMES:
        return _FORMAT_NAMES[made.format]
    return ""


def _check_text(made, text):
    if made.min_length is not None and len(text) < made.min_length:
        return f"needs at least {made.min_length} characters."
    if made.max_length is not None and len(text) > made.max_length:
        return f"can hold at most {made.max_length} characters."
    fmt = made.format
    fits = {
        "email": lambda t: bool(_EMAIL.match(t)),
        "uri": lambda t: bool(_URI.match(t)),
        "date": lambda t: _parses(datetime.date.fromisoformat, t),
        "date-time": lambda t: _parses(datetime.datetime.fromisoformat, t),
    }.get(fmt)
    if fits and not fits(text):
        return f"must be {_FORMAT_NAMES[fmt]}."
    return None


def _parses(parse, text):
    try:
        parse(text)
    except ValueError:
        return False
    return True


def _read_number(made, text):
    """(value, problem) for a number field's text."""
    try:
        value = int(text) if made.kind == INTEGER else float(text)
    except ValueError:
        return None, f"must be {hint(made)}."
    # float() takes "nan" and "inf", which json.dumps writes as NaN and
    # Infinity: not JSON, so the CLI could not read the answer.
    if made.kind == NUMBER and not math.isfinite(value):
        return None, f"must be {hint(made)}."
    if ((made.minimum is not None and value < made.minimum)
            or (made.maximum is not None and value > made.maximum)):
        return None, f"must be {hint(made)}."
    return value, None


def collect(fields, answers):
    """The content to send for `answers`, a dict of key to what the dialog
    holds (text for a text or number field, a bool, the chosen value or None,
    a list of chosen values), or a Problem with the first field that cannot
    be sent. An empty optional field is left out of the content."""
    content = {}
    for made in fields:
        raw = answers.get(made.key)
        name = made.label
        if made.kind == BOOLEAN:
            content[made.key] = bool(raw)
            continue
        if made.kind == MULTI:
            chosen = list(raw or [])
            if made.required and not chosen:
                return Problem(made.key, f"{name}: choose at least one.")
            if made.min_items is not None and chosen and len(chosen) < made.min_items:
                return Problem(made.key, f"{name}: choose at least {made.min_items}.")
            if made.max_items is not None and len(chosen) > made.max_items:
                return Problem(made.key, f"{name}: choose at most {made.max_items}.")
            if chosen or made.required:
                content[made.key] = chosen
            continue
        if made.kind == CHOICE:
            if raw is None:
                if made.required:
                    return Problem(made.key, f"{name}: choose one.")
                continue
            content[made.key] = raw
            continue
        text = str(raw or "").strip()
        if not text:
            if made.required:
                return Problem(made.key, f"{name}: this field is required.")
            continue
        if made.kind in (NUMBER, INTEGER):
            value, problem = _read_number(made, text)
            if problem:
                return Problem(made.key, f"{name} {problem}")
            content[made.key] = value
            continue
        problem = _check_text(made, text)
        if problem:
            return Problem(made.key, f"{name} {problem}")
        content[made.key] = text
    return content


def answer(action, content=None):
    """The control response body for an elicitation."""
    body = {"action": action}
    if action == ACCEPT and content is not None:
        body["content"] = content
    return body
