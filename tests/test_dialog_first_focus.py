"""Each dialog is read from the focus Windows gives it, and from nothing else.

A dialog activating gives keyboard focus to its first focusable control. A
constructor that also calls SetFocus on it raises a second focus event, and
the screen reader reads the control twice, on every dialog below. So the
control has to be first, and nothing may focus it from the constructor.

Built hidden: nothing is shown and focus does not move.
"""

import inspect
from types import SimpleNamespace

import pytest

import elicitation as el
from helpers import settings_arguments, tab_stops


wx = pytest.importorskip("wx")

pytestmark = pytest.mark.usefixtures("no_focus")

from ui.choice_dialog import ChoiceDialog  # noqa: E402
from ui.commands_dialog import CommandsDialog  # noqa: E402
from ui.copy_code_dialog import CopyCodeDialog  # noqa: E402
from ui.drive_dialog import DriveDialog  # noqa: E402
from ui.elicitation_dialog import (  # noqa: E402
    ElicitationFormDialog,
    ElicitationUrlDialog,
)
from ui.find_dialog import FindDialog  # noqa: E402
from ui.mcp_add_dialog import McpAddDialog  # noqa: E402
from ui.mcp_dialog import McpDialog  # noqa: E402
from ui.mcp_json_dialog import McpJsonDialog  # noqa: E402
from ui.onboarding_dialog import (  # noqa: E402
    OptionalFeaturesDialog,
    ProjectFolderDialog,
)
from ui.session_dialog import SessionDialog  # noqa: E402
from ui.settings_dialog import SettingsDialog  # noqa: E402
from ui.sign_in_dialog import (  # noqa: E402
    _CodeDialog,
    _ResultDialog,
    _WaitingDialog,
)
from ui.take_over_dialog import TakeOverDialog  # noqa: E402
from ui.welcome_window import (  # noqa: E402
    SetupRecord,
    SummaryDialog,
    WelcomeWindow,
)


FORM = {"mcp_server_name": "probe", "message": "Details.",
        "requested_schema": {"properties": {"name": {"type": "string"}}}}
URL = {"mcp_server_name": "probe", "message": "Sign in.", "mode": "url",
       "url": "https://example.com/"}

SESSION = SimpleNamespace(last_modified=1_761_000_000_000, custom_title=None,
                          summary="A conversation", first_prompt=None,
                          session_id="x")

# (class, build(), the control focus has to land on)
DIALOGS = [
    (SessionDialog, lambda: SessionDialog(None, [SESSION]), "listbox"),
    (CopyCodeDialog,
     lambda: CopyCodeDialog(None, [{"text": "dir", "block": False}]), "list"),
    (ChoiceDialog,
     lambda: ChoiceDialog(None, "Pick:", "Pick", ["a", "b"], step=True),
     "list"),
    (FindDialog, lambda: FindDialog(None, "", lambda _t: None), "entry"),
    (TakeOverDialog, lambda: TakeOverDialog(None, "What instead?"), "entry"),
    (DriveDialog, lambda: DriveDialog("Self Drive", "I will press Save.",
                                      (("&Continue", "continue"),
                                       ("&Skip", "skip")),
                                      "skip", lambda _a: None),
     "continue_button"),
    (ProjectFolderDialog, lambda: ProjectFolderDialog(None), "shortcut_check"),
    (OptionalFeaturesDialog,
     lambda: OptionalFeaturesDialog(None, True, False, False, 140, 490,
                                    "double tap Control"),
     "voice_input_check"),
    (McpDialog,
     lambda: McpDialog(None, {"mcpServers": [{"name": "hydra",
                                              "status": "connected"}]},
                       lambda: None, lambda *_a: None, lambda _n: None,
                       lambda *_a: None, lambda *_a: None, set,
                       lambda _n: None),
     "list"),
    (McpAddDialog, lambda: McpAddDialog(None), "name"),
    (McpJsonDialog, lambda: McpJsonDialog(None), "json"),
    (CommandsDialog, lambda: CommandsDialog(None, [], claude_listed=False),
     "search"),
    (ElicitationFormDialog,
     lambda: ElicitationFormDialog(None, el.read_request(FORM)), "first_field"),
    (ElicitationUrlDialog,
     lambda: ElicitationUrlDialog(None, el.read_request(URL)), "text"),
    (WelcomeWindow, lambda: WelcomeWindow(lambda: None), "button"),
    (SummaryDialog, lambda: SummaryDialog(None, SetupRecord()), "start"),
    (_WaitingDialog, lambda: _WaitingDialog(None), "continue_btn"),
    (_CodeDialog, lambda: _CodeDialog(None, "Paste the code.", bool), "code"),
    (_ResultDialog,
     lambda: _ResultDialog(None, "Not signed in", "It failed.", True),
     "ok_btn"),
    # A tabbed dialog lands on its tab list, as activation puts it there.
    (SettingsDialog,
     lambda: SettingsDialog(None, **settings_arguments()), "notebook"),
]


@pytest.mark.parametrize("cls, build, attr", DIALOGS,
                         ids=[cls.__name__ for cls, _b, _a in DIALOGS])
def test_the_control_is_the_first_thing_focus_can_land_on(app, cls, build, attr):
    dialog = build()
    try:
        assert tab_stops(dialog)[0] is getattr(dialog, attr)
    finally:
        dialog.Destroy()


@pytest.mark.parametrize("cls", [cls for cls, _b, _a in DIALOGS],
                         ids=[cls.__name__ for cls, _b, _a in DIALOGS])
def test_nothing_is_focused_from_the_constructor(cls):
    assert "SetFocus" not in inspect.getsource(cls.__init__)
