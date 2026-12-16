"""MCP elicitation: reading a server's form, checking the answers, and the
dialogs that ask. The request is in the shape the CLI sends.

Built hidden: nothing is shown and focus does not move.
"""

import asyncio
import json

import pytest

import elicitation as el
from engine import Engine
from helpers import heard_name


PROBE = {
    "subtype": "elicitation",
    "mcp_server_name": "probe",
    "message": "Booking details for the probe.",
    "mode": "form",
    "requested_schema": {
        "type": "object",
        "properties": {
            "newsletter": {"type": "boolean", "title": "Send me the newsletter",
                           "default": False},
            "name": {"type": "string", "title": "Your name",
                     "description": "As it should appear on the ticket."},
            "email": {"type": "string", "title": "Email", "format": "email",
                      "default": ""},
            "seats": {"type": "integer", "title": "Seats", "minimum": 1,
                      "maximum": 6, "default": 1},
            "colour": {"type": "string", "title": "Colour",
                       "enum": ["Red", "Green", "Blue"], "default": "Green"},
        },
        "required": ["name"],
    },
    "property_order": ["name", "email", "seats", "colour", "newsletter"],
}

URL = {"subtype": "elicitation", "mcp_server_name": "probe",
       "message": "Sign in to the probe service.", "mode": "url",
       "url": "https://example.com/", "elicitation_id": "probe-1"}


def test_fields_follow_the_servers_order_not_the_schemas():
    request = el.read_request(PROBE)
    assert [f.key for f in request.fields] == [
        "name", "email", "seats", "colour", "newsletter"]
    kinds = {f.key: f.kind for f in request.fields}
    assert kinds == {"name": el.TEXT, "email": el.TEXT, "seats": el.INTEGER,
                     "colour": el.CHOICE, "newsletter": el.BOOLEAN}


def test_every_enum_form_gives_values_and_labels():
    for spec in ({"type": "string", "oneOf": [{"const": "r", "title": "Red"}]},
                 {"type": "string", "enum": ["r"], "enumNames": ["Red"]}):
        assert el.read_fields({"properties": {"c": spec}})[0].options == [("r", "Red")]
    multi = el.read_fields({"properties": {"m": {
        "type": "array", "items": {"anyOf": [{"const": "a", "title": "A"}]},
        "maxItems": 1}}})[0]
    assert (multi.kind, multi.options, multi.max_items) == (el.MULTI, [("a", "A")], 1)


def test_a_url_request_has_no_fields():
    request = el.read_request(URL)
    assert (request.mode, request.url, request.fields) == (
        "url", "https://example.com/", [])


def answers(**changed):
    base = {"name": "Ann", "email": "", "seats": "2", "colour": "Blue",
            "newsletter": True}
    base.update(changed)
    return base


def test_valid_answers_are_typed_and_empty_optional_ones_left_out():
    content = el.collect(el.read_request(PROBE).fields, answers())
    assert content == {"name": "Ann", "seats": 2, "colour": "Blue",
                       "newsletter": True}


@pytest.mark.parametrize("changed, key, words", [
    ({"name": "  "}, "name", "required"),
    ({"email": "ann"}, "email", "email address"),
    ({"seats": "7"}, "seats", "from 1 to 6"),
    ({"seats": "two"}, "seats", "whole number"),
])
def test_a_problem_names_the_field_and_what_is_wrong(changed, key, words):
    problem = el.collect(el.read_request(PROBE).fields, answers(**changed))
    assert isinstance(problem, el.Problem)
    assert problem.key == key and words in problem.message


@pytest.mark.parametrize("text", ["nan", "inf", "-Infinity", "1e999"])
def test_a_number_json_cannot_carry_is_refused(text):
    # json.dumps writes these as NaN or Infinity, which the CLI cannot parse.
    price = el.Field(key="price", label="Price", kind=el.NUMBER)
    problem = el.collect([price], {"price": text})
    assert isinstance(problem, el.Problem) and problem.key == "price"


def test_only_accept_carries_content():
    assert el.answer(el.ACCEPT, {"a": 1}) == {"action": "accept", "content": {"a": 1}}
    assert el.answer(el.DECLINE, {"a": 1}) == {"action": "decline"}


# ---- the engine's hook on the SDK -------------------------------------


class _Transport:
    def __init__(self):
        self.written = []

    async def write(self, line):
        self.written.append(json.loads(line))


class _Query:
    def __init__(self):
        self.transport = _Transport()
        self.others = []

    async def _handle_control_request(self, request):
        self.others.append(request)


def _engine(handler):
    engine = Engine(on_event=lambda *_a: None, permission_handler=None,
                    elicitation_handler=handler)
    engine.client = type("Client", (), {"_query": _Query()})()
    engine._take_elicitations()
    return engine, engine.client._query


def test_the_engine_answers_an_elicitation_and_passes_the_rest_on():
    async def handler(request):
        return el.answer(el.ACCEPT, {"server": request.server})

    _eng, query = _engine(handler)
    asyncio.run(query._handle_control_request(
        {"type": "control_request", "request_id": "r1", "request": PROBE}))
    asyncio.run(query._handle_control_request(
        {"type": "control_request", "request_id": "r2",
         "request": {"subtype": "can_use_tool"}}))
    assert query.transport.written == [{"type": "control_response", "response": {
        "subtype": "success", "request_id": "r1",
        "response": {"action": "accept", "content": {"server": "probe"}}}}]
    assert [r["request_id"] for r in query.others] == ["r2"]


def test_a_failing_handler_cancels_rather_than_leaving_the_server_waiting():
    async def handler(_request):
        raise RuntimeError("no window")

    _eng, query = _engine(handler)
    asyncio.run(query._handle_control_request(
        {"type": "control_request", "request_id": "r1", "request": URL}))
    assert query.transport.written[0]["response"]["response"] == {"action": "cancel"}


# ---- the dialogs ------------------------------------------------------


wx = pytest.importorskip("wx")


@pytest.mark.usefixtures("no_focus", "app")
def test_the_form_starts_from_the_servers_defaults():
    from ui.elicitation_dialog import NOT_CHOSEN, ElicitationFormDialog

    dialog = ElicitationFormDialog(None, el.read_request(PROBE))
    try:
        assert dialog.answers() == {"name": "", "email": "", "seats": "1",
                                    "colour": "Green", "newsletter": False}
        colour = dialog._targets["colour"]
        assert colour.GetString(0) == NOT_CHOSEN
        name = dialog._targets["name"]
        assert heard_name(name) == "Your name, required. As it should appear on the ticket."
        assert dialog.GetDefaultItem() is None
    finally:
        dialog.Destroy()


@pytest.mark.usefixtures("no_focus", "app")
def test_the_url_dialog_shows_the_address_first_and_has_no_default():
    from ui.elicitation_dialog import ElicitationUrlDialog

    dialog = ElicitationUrlDialog(None, el.read_request(URL))
    try:
        first = dialog.text.GetValue().splitlines()
        assert first[1] == "https://example.com/"
        assert dialog.GetDefaultItem() is None
    finally:
        dialog.Destroy()


@pytest.mark.usefixtures("no_focus", "app")
@pytest.mark.parametrize("url", [r"C:\Users\me\Downloads\setup.exe",
                                 "file:///C:/Windows/System32/calc.exe",
                                 r"\\server\share\setup.exe"])
def test_an_address_that_is_not_a_web_page_is_never_offered(url):
    from ui.elicitation_dialog import ElicitationUrlDialog

    dialog = ElicitationUrlDialog(None, el.read_request({**URL, "url": url}))
    try:
        assert dialog.FindWindow(wx.ID_OK) is None
        assert "not a web page" in dialog.text.GetValue()
    finally:
        dialog.Destroy()
