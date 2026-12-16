"""macOS's way back to the projects folder (`folder_links`): a link on the
desktop, which Finder shows as an alias, named after the folder. Nothing is
pinned: Finder's sidebar has no supported way in."""

import os
import subprocess


SHORTCUT_LABEL = "Put an &alias to it on the desktop"
PIN_LABEL = None
SHORTCUT_NAME = "desktop alias"
PIN_NAME = ""
FILE_MANAGER = "Fi&nder"


def open_folder(path):
    """`open`, which shows a folder in Finder and brings Finder to the
    front."""
    result = subprocess.run(["open", path], capture_output=True, text=True)
    if result.returncode != 0:
        raise OSError(result.stderr.strip() or "Finder would not open it")


class _Links:
    def make_link(self, folder):
        desktop = os.path.expanduser("~/Desktop")
        name = os.path.basename(os.path.normpath(folder)) or "Projects"
        path = os.path.join(desktop, name)
        if os.path.islink(path) and os.path.realpath(path) == os.path.realpath(folder):
            return path
        os.symlink(folder, path)
        return path

    def remove_link(self, path, folder):
        """Only a link that still leads to `folder`: one the user has
        deleted or repointed is theirs now."""
        if not path or not os.path.islink(path):
            return False
        if os.path.realpath(path) != os.path.realpath(folder):
            return False
        os.remove(path)
        return True

    def pin(self, folder):
        raise OSError("Finder's sidebar cannot be changed by an app")

    def unpin(self, folder):
        pass


class session:
    def __enter__(self):
        return _Links()

    def __exit__(self, *_exc):
        pass
