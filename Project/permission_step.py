"""One system permission as first-run setup asks for it (`permissions`)."""

from dataclasses import dataclass
from typing import Callable


@dataclass
class Step:
    """`granted()` is True or False, or None where the system will not say.
    `ask()` raises the system's prompt, or opens the settings page where the
    permission is switched on, and returns once the prompt has been answered
    where the system says when; it is run off the GUI thread unless
    `on_main`. `in_settings` marks a permission turned on in the system's
    settings rather than in a prompt, which setup then waits for, watching
    `granted()` off the GUI thread. `restart` marks one that takes effect
    only once Claudio is opened again."""

    key: str
    title: str
    why: str
    how: str
    done: str
    later: str
    granted: Callable[[], object]
    ask: Callable[[], None]
    in_settings: bool = False
    restart: bool = False
    # `done` as it reads once Claudio has been reopened, for one with
    # `restart`; empty where `done` says the same.
    reopened: str = ""
    # Called once the step has been put to the user, whatever they answer,
    # so the feature's own one-off offer is not made again later.
    offered: Callable[[], None] = lambda: None
    # Whether the user has already agreed in Claudio, for a permission whose
    # state macOS will not tell: setup does not ask again.
    agreed: Callable[[], bool] = lambda: False
    # `ask` raises the system's dialog and returns at once, so it is made on
    # the GUI thread: made from another, the dialog opens behind.
    on_main: bool = False
    # Puts the keyboard on Claudio's own switch where the permission is
    # turned on, once the settings page is in front; True once it has.
    # Called off the GUI thread, again until it says True.
    point_at_switch: Callable[[], bool] = lambda: True
    # Whether the system is offering to quit Claudio, once given, to apply
    # one with `restart`: Claudio holds back from the front until it is
    # answered. Called off the GUI thread.
    quit_offered: Callable[[], bool] = lambda: False
    # Opens the settings page where the permission is switched on, for when
    # `ask` brings up no window: a system that shows its prompt once only
    # shows nothing to a second request. None where there is no such page.
    open_settings: Callable[[], None] | None = None
