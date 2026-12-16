"""Each field in the MCP add dialogs is named by its own label.

A screen reader names a field after the static text created just before it,
not the one laid out above it. A control created before its label is named
after the PREVIOUS field's label, and the first field gets no name at all.

Built hidden: nothing is shown and focus does not move.
"""

import pytest


wx = pytest.importorskip("wx")

pytestmark = pytest.mark.usefixtures("no_focus")

from helpers import heard_name  # noqa: E402
from ui.mcp_add_dialog import McpAddDialog  # noqa: E402
from ui.mcp_json_dialog import McpJsonDialog  # noqa: E402


@pytest.mark.parametrize("make, fields", [
    (McpAddDialog, {"name": "Name:", "kind": "Kind:",
                    "target": "Command that starts it:",
                    "extras": "Environment variables, one NAME=value per line:",
                    "scope": "Applies to:"}),
    (McpJsonDialog, {"json": "JSON from the server's instructions:",
                     "name": "Name, if the JSON does not give one:",
                     "scope": "Applies to:"}),
])
def test_every_field_is_named_by_its_own_label(app, make, fields):
    dialog = make(None)
    try:
        for attr, label in fields.items():
            assert heard_name(getattr(dialog, attr)) == label
    finally:
        dialog.Destroy()
