"""Ways back to the projects folder from outside Claudio: a link on the
desktop, and on Windows a pin in File Explorer's Quick access. Many users
never look in their user folder, which is where the recommended projects
folder is made.

Claudio records what it made (`SHORTCUT`, `PINNED`) and moves only that when
the projects folder changes, so a shortcut or pin the user made themselves is
never touched, and nothing is left pointing at an old folder.

A failure is reported and nothing else depends on it. Links are made and
moved on a worker thread, never the UI one: `set_root` and
`add_in_background` start it.

The platform supplies:
  - `SHORTCUT_LABEL`, `PIN_LABEL`: the setup checkboxes' labels; PIN_LABEL is
    None where nothing can be pinned.
  - `SHORTCUT_NAME`, `PIN_NAME`: each link as a failure names it.
  - `FILE_MANAGER`: the system's file manager, as a menu item names it.
  - `open_folder(path)`: show the folder in it. Raises OSError.
  - `session()`: a `with` block giving `make_link(folder)` (returns the
    link's path), `remove_link(path, folder)` (only if it still leads to
    `folder`; says whether it did), `pin(folder)` and `unpin(folder)`.
"""

import sys
import threading

import settings
from applog import log
from paths import same_folder


if sys.platform == "win32":
    from win.folder_links import (
        FILE_MANAGER,
        PIN_LABEL,
        PIN_NAME,
        SHORTCUT_LABEL,
        SHORTCUT_NAME,
        open_folder,
        session,
    )
elif sys.platform == "darwin":
    from mac.folder_links import (
        FILE_MANAGER,
        PIN_LABEL,
        PIN_NAME,
        SHORTCUT_LABEL,
        SHORTCUT_NAME,
        open_folder,
        session,
    )
else:
    raise ImportError(f"No folder links for {sys.platform}: the Windows ones "
                      "are win/folder_links.py")


# ---- what callers use -------------------------------------------------------

def add(folder, shortcut, pin):
    """Make the chosen links to `folder`. Returns a sentence per failure."""
    problems = []
    with session() as links:
        if shortcut:
            try:
                settings.PROJECTS_SHORTCUT.save(links.make_link(folder))
            except Exception as exc:
                problems.append(f"The {SHORTCUT_NAME} could not be made: {exc}")
        if pin and PIN_LABEL:
            try:
                links.pin(folder)
                settings.PROJECTS_PINNED.save(folder)
            except Exception as exc:
                problems.append(f"The folder could not be {PIN_NAME}: {exc}")
    return problems


def follow(old, new):
    """Move whatever Claudio made for `old` across to `new`. Returns a
    sentence per failure."""
    shortcut = settings.PROJECTS_SHORTCUT.get()
    move_pin = same_folder(settings.PROJECTS_PINNED.get(), old)
    if not (shortcut or move_pin) or same_folder(old, new):
        return []
    move_shortcut = False
    problems = []
    with session() as links:
        try:
            move_shortcut = links.remove_link(shortcut, old)
        except Exception as exc:
            problems.append(f"The old {SHORTCUT_NAME} could not be moved: {exc}")
        if move_pin:
            try:
                links.unpin(old)
            except Exception as exc:
                # A pin left on the old folder is untidy, not broken; the
                # new one is what matters, so this is logged, not reported.
                log(f"could not unpin {old}: {exc}", name="background")
    settings.save({settings.PROJECTS_SHORTCUT: None,
                   settings.PROJECTS_PINNED: None})
    return problems + add(new, move_shortcut, move_pin)


def set_root(folder, on_problems=None):
    """Save `folder` as the projects folder and move Claudio's links to it,
    on a thread. `on_problems(list)` is called there if anything failed."""
    old = settings.PROJECTS_ROOT.get()
    settings.PROJECTS_ROOT.save(folder)
    if old and not same_folder(old, folder):
        def work():
            problems = follow(old, folder)
            if problems and on_problems:
                on_problems(problems)

        threading.Thread(target=work, name="folder-links",
                         daemon=True).start()


def add_in_background(folder, shortcut, pin, on_problems=None):
    if not (shortcut or pin):
        return

    def work():
        problems = add(folder, shortcut, pin)
        if problems and on_problems:
            on_problems(problems)

    threading.Thread(target=work, name="folder-links", daemon=True).start()
