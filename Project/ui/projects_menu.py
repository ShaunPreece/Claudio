"""The Projects menu: one item per subfolder of the projects root, rebuilt each
time the menu opens, plus creating a project and opening any folder. A project
opens in its own window, except from the hub (a window sitting in the projects
root itself), which moves into it.

THE PROJECTS COME FIRST AND NOTHING ABOVE THEM HAS A MNEMONIC. A menu
mnemonic beats first letter navigation, and a unique one ACTIVATES its item
rather than moving to it, so a top-level mnemonic takes a letter from a
project: an F mnemonic opens its item instead of reaching a project called
FireStick.
Project names are the user's, so no letter can be reserved in advance: the
housekeeping lives in a submenu, where its mnemonics are in a namespace of
their own.
"""

import os
import threading

import wx

import autostart
import folder_links
import foreground
import peers
import project_tools
import settings
from launcher import launch_new_instance
from paths import same_folder


ID_NEW_PROJECT = wx.NewIdRef()
ID_NEW_WINDOW = wx.NewIdRef()
ID_OPEN_ASSISTANT = wx.NewIdRef()
ID_SET_PROJECTS_ROOT = wx.NewIdRef()
ID_SHOW_PROJECTS_ROOT = wx.NewIdRef()

_BAD_NAME_CHARS = '<>:"/\\|?*'


class ProjectsMenu:
    def __init__(self, frame):
        self.frame = frame
        self.menu = None
        self._item_ids = []

    def build(self, menubar):
        menu = wx.Menu()
        # The projects are inserted above this (`repopulate`), so opening the
        # menu lands on one and every project's first letter reaches it.
        menu.AppendSeparator()
        menu.Append(ID_OPEN_ASSISTANT, "Assistant\tCtrl+Shift+A",
                    "Open the Claudio Assistant, the one window for anything "
                    "outside a specific project")
        menu.AppendSubMenu(self._actions(), "Project folder actions",
                           "Create a project, open a folder as one, or choose "
                           "where your projects live")
        self.menu = menu
        menubar.Append(menu, "&Projects")
        frame = self.frame
        frame.Bind(wx.EVT_MENU, self.on_new_project, id=ID_NEW_PROJECT)
        frame.Bind(wx.EVT_MENU, self._on_open_folder, id=ID_NEW_WINDOW)
        frame.Bind(wx.EVT_MENU, self.open_assistant, id=ID_OPEN_ASSISTANT)
        frame.Bind(wx.EVT_MENU, self._on_set_root, id=ID_SET_PROJECTS_ROOT)
        frame.Bind(wx.EVT_MENU, self._on_show_root, id=ID_SHOW_PROJECTS_ROOT)

    @staticmethod
    def _actions():
        """The housekeeping items. They keep their mnemonics down here, where
        the only names they compete with are each other's."""
        actions = wx.Menu()
        actions.Append(ID_NEW_PROJECT, "&Create new project...\tCtrl+Shift+N",
                       "Create a new empty project folder and open it in a "
                       "new window")
        actions.Append(ID_NEW_WINDOW, "&Open folder as project...",
                       "Open any folder as a project in a separate window")
        actions.Append(ID_SET_PROJECTS_ROOT, "Set projects &folder...",
                       "Choose the root folder that contains all your projects")
        actions.Append(ID_SHOW_PROJECTS_ROOT,
                       f"Open projects folder in {folder_links.FILE_MANAGER}",
                       "Show the folder that contains all your projects")
        return actions

    def repopulate(self):
        frame = self.frame
        for item_id in self._item_ids:
            frame.Unbind(wx.EVT_MENU, id=item_id)
            item = self.menu.FindItemById(item_id)
            if item:
                self.menu.Delete(item)
        self._item_ids = []

        root = project_tools.projects_root()
        if root is None:
            return
        for position, name in enumerate(project_tools.project_names(root)):
            full_path = os.path.join(root, name)
            item_id = wx.NewIdRef()
            # ABOVE THE SEPARATOR, in the order they were sorted into. An
            # ampersand in a folder name is a mnemonic marker to wx: "R&D"
            # would read as "RD" and claim D for itself.
            self.menu.Insert(position, item_id, name.replace("&", "&&"),
                             full_path)
            frame.Bind(wx.EVT_MENU, lambda _, p=full_path: self.open(p), id=item_id)
            self._item_ids.append(item_id)

    def open_assistant(self, _event=None):
        """The Assistant's window: one window, one folder and one history
        whether it is reached from here or through the Voice Assistant. It
        belongs to the background Claudio, so this asks that process for it."""
        host = self.frame.background
        if host is not None:
            host.show_assistant()
            return
        threading.Thread(target=self._ask_for_assistant,
                         name="open-assistant", daemon=True).start()

    def _ask_for_assistant(self):
        """Off the GUI thread: a process that does not answer holds the pipe
        for seconds, and starting one waits on CreateProcess."""
        if peers.show_assistant():
            return
        # Starting a background takes seconds, which in silence sounds like
        # a key that did nothing.
        wx.CallAfter(self.frame.transcript.announce, "Opening the Assistant.")
        try:
            autostart.start_now(show_assistant=True)
        except OSError as exc:
            wx.CallAfter(self.frame.notify,
                         f"The Assistant could not be started: {exc}",
                         "Claudio Assistant")

    def open(self, folder):
        frame = self.frame
        root = settings.PROJECTS_ROOT.get()
        in_hub = same_folder(frame.cwd, root)
        # The launcher stays on the projects folder for the phone to reach.
        name = os.path.basename(folder)
        if not in_hub or frame.launcher:
            self._launch(folder, f"Opening {name}.")
            return
        # Moving the window would end its conversation, stopping a turn part
        # way through, and cut off a phone on Remote Control, so a window
        # already in use keeps its session and the project gets its own.
        if frame.conversation_in_progress() or frame.remote.active:
            self._launch(folder, f"Opening {name} in a new window, so this "
                                 "conversation carries on.")
            return
        frame.restart_engine(cwd=folder)

    def _launch(self, folder, said):
        """Open `folder` in a window of its own, saying `said`, or why it
        cannot be started. The window takes a second or more to appear, and
        in silence that sounds like a key that did nothing."""
        try:
            launch_new_instance(folder,
                                opener=foreground.own_handle(self.frame))
        except OSError as exc:
            self.frame.notify(f"Could not open {folder} in a new window: {exc}",
                              "Projects")
            return
        self.frame.transcript.announce(said)

    def _on_set_root(self, _event):
        current = settings.PROJECTS_ROOT.get() or os.path.expanduser("~")
        dlg = wx.DirDialog(
            self.frame, "Choose the root folder that contains all your projects",
            defaultPath=current,
        )
        try:
            if dlg.ShowModal() == wx.ID_OK:
                folder_links.set_root(dlg.GetPath(), self.frame.links_problems)
                self.frame.transcript.announce(
                    f"Projects folder set to {dlg.GetPath()}.")
        finally:
            dlg.Destroy()

    def _on_show_root(self, _event):
        root = project_tools.projects_root()
        if root is None:
            self.frame.notify(
                "No projects folder is set. Choose one with Set projects "
                "folder, under Project folder actions on the Projects "
                "menu.", "Projects folder")
            return
        try:
            folder_links.open_folder(root)
        except OSError as exc:
            self.frame.notify(f"Could not open the projects folder: {exc}",
                              "Projects folder")

    def on_new_project(self, _event=None):
        """An empty folder under the projects root, opened in its own window.
        No scaffolding, not even a CLAUDE.md: Claude Code never writes one
        itself, and it would teach every project a convention its owner did
        not choose."""
        frame = self.frame
        root = settings.PROJECTS_ROOT.get()
        if not root or not os.path.isdir(root):
            dlg = wx.DirDialog(
                frame, "Choose the folder that will contain your projects",
                defaultPath=os.path.expanduser("~"),
            )
            try:
                if dlg.ShowModal() != wx.ID_OK:
                    return
                root = dlg.GetPath()
                folder_links.set_root(root, frame.links_problems)
            finally:
                dlg.Destroy()

        dlg = wx.TextEntryDialog(frame, "Name for the new project:", "Create new project")
        try:
            if dlg.ShowModal() != wx.ID_OK:
                return
            name = dlg.GetValue().strip()
        finally:
            dlg.Destroy()

        if not name:
            return
        if name in (".", "..") or any(ch in _BAD_NAME_CHARS for ch in name):
            frame.notify(
                f'"{name}" is not a valid folder name. Avoid these '
                'characters: < > : " / \\ | ? *',
                "New project",
            )
            return

        path = os.path.join(root, name)
        if os.path.exists(path):
            resp = wx.MessageBox(
                f"A project called {name} already exists.\n\n"
                "Open it in a new window instead?",
                "Project already exists",
                wx.YES_NO | wx.ICON_QUESTION,
                frame,
            )
            if resp == wx.YES:
                self._launch(path, f"Opening {name}.")
            return

        try:
            os.makedirs(path)
        except OSError as exc:
            frame.notify(f"Could not create the project {name}: {exc}", "New project")
            return
        self._launch(path,
                     f"Created project {name}. Opening it in a new window.")

    def _on_open_folder(self, _event):
        dlg = wx.DirDialog(
            self.frame, "Choose a project folder to open in a new window",
            defaultPath=self.frame.cwd,
        )
        try:
            if dlg.ShowModal() == wx.ID_OK:
                path = dlg.GetPath()
                # A drive's root has no name of its own.
                self._launch(path,
                             f"Opening {os.path.basename(path) or path}.")
        finally:
            dlg.Destroy()
