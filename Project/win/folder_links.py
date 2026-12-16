"""Windows' ways back to the projects folder (`folder_links`): a shortcut on
the desktop and a pin in File Explorer's Quick access.

Pinning has no supported API. It invokes the folder's own "Pin to Quick
access" command (`pintohome`), as Explorer's context menu does; Windows 10 and
11 both answer it.

COM work, so every function here runs on a worker thread, never the UI one.
"""

import os

from paths import same_folder


SHORTCUT_LABEL = "Put a &shortcut to it on the desktop"
PIN_LABEL = "&Pin it to Quick access in File Explorer"
SHORTCUT_NAME = "desktop shortcut"
PIN_NAME = "pinned to Quick access"
FILE_MANAGER = "File &Explorer"


def open_folder(path):
    os.startfile(path)  # noqa: S606  (the user's own projects folder)


# The Quick access folder, whose items carry the unpin command.
_QUICK_ACCESS = "shell:::{679f85cb-0220-4080-b29b-5540cc05aab6}"


class session:
    """COM for the life of a `with` block on this thread, and the links made
    through it."""

    def __enter__(self):
        import pythoncom
        import win32com.client

        pythoncom.CoInitialize()
        self._client = win32com.client
        return self

    def __exit__(self, *_exc):
        import pythoncom

        pythoncom.CoUninitialize()

    def _shell(self):
        return self._client.Dispatch("Shell.Application")

    def _wscript(self):
        return self._client.Dispatch("WScript.Shell")

    # ---- the desktop shortcut -----------------------------------------------

    def make_link(self, folder):
        """Named after the folder, on the desktop Windows reports, which
        OneDrive can have moved."""
        wscript = self._wscript()
        desktop = wscript.SpecialFolders("Desktop")
        name = os.path.basename(os.path.normpath(folder)) or "Projects"
        path = os.path.join(desktop, f"{name}.lnk")
        link = wscript.CreateShortcut(path)
        link.TargetPath = folder
        link.Description = "Your Claude projects folder"
        link.Save()
        return path

    def remove_link(self, path, folder):
        """A shortcut the user has deleted or repointed is theirs now, and is
        left alone."""
        if not path or not os.path.isfile(path):
            return False
        if not same_folder(self._wscript().CreateShortcut(path).TargetPath,
                           folder):
            return False
        os.remove(path)
        _tell_explorer_deleted(path)
        return True

    # ---- the Quick access pin -----------------------------------------------

    def pin(self, folder):
        item = self._shell().Namespace(folder)
        if item is None:
            raise OSError(f"Windows could not find {folder}")
        item.Self.InvokeVerb("pintohome")

    def unpin(self, folder):
        quick = self._shell().Namespace(_QUICK_ACCESS)
        if quick is None:
            return
        for item in quick.Items():
            if same_folder(item.Path, folder):
                item.InvokeVerb("unpinfromhome")
                return


def _tell_explorer_deleted(path):
    """Tell Explorer a file has gone. A desktop in OneDrive does not notice a
    plain delete, and keeps showing a shortcut that opens nothing until it
    is refreshed by hand."""
    import ctypes

    SHCNE_DELETE, SHCNF_PATHW = 0x4, 0x5
    ctypes.windll.shell32.SHChangeNotify(SHCNE_DELETE, SHCNF_PATHW,
                                         ctypes.c_wchar_p(path), None)
