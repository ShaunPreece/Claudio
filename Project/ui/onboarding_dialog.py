"""The onboarding dialogs after sign-in: the "where should Claude work?" chooser
for the projects folder, then the optional background features.

A project is just any folder; the chooser lets the user set one up without
hunting through a file browser on their first launch.

Two options, each a distinct button so it is its own Tab stop and is spoken
in full by every screen reader (a RadioBox hides its other options behind arrow
keys, which is easy to miss when Tabbing):
  1. Create a ClaudeProjects folder in their user account (the recommended,
     zero-effort option, e.g. C:\\Users\\<name>\\ClaudeProjects).
  2. Choose an existing folder, or create a new one, via the native browser.

Above them, ticked checkboxes add a link on the desktop and, on Windows, a
Quick access pin, since many users never look in their user folder
(`folder_links`).

There is no Skip: the projects folder is what the Projects menu and the Project
Launcher work from. Escape or closing the window asks again at the next launch.
Focus starts on the first checkbox, where a stray Enter carried over from the
previous dialog does nothing.
"""

import os

import wx

import background
import folder_links
from system_names import COMPUTER, HOME_FOLDER, SIGN_IN
from ui.dark_mode import ThemedDialog
from ui.paragraphs import add_paragraphs


# Name of the folder created in the user's home for the recommended option.
DEFAULT_FOLDER_NAME = "ClaudeProjects"

# Choice tokens returned by get_choice().
CHOICE_HOME = "home"
CHOICE_BROWSE = "browse"
CHOICE_CLOSED = "closed"


def _escape_cancels(dialog):
    """Make Escape end `dialog` with wx.ID_CANCEL.

    NEITHER DIALOG HAS A CANCEL BUTTON, and wx turns Escape into a click on
    one: with none, Escape on the folder chooser beeps and does nothing, and
    on the features dialog it falls through to Continue and applies the
    ticks.
    """
    def on_key(event):
        if event.GetKeyCode() == wx.WXK_ESCAPE:
            dialog.EndModal(wx.ID_CANCEL)
            return
        event.Skip()

    dialog.Bind(wx.EVT_CHAR_HOOK, on_key)


def default_home_folder():
    """Absolute path of the recommended ClaudeProjects folder in the user's
    home. Does not create it; the caller does that only if chosen."""
    return os.path.join(os.path.expanduser("~"), DEFAULT_FOLDER_NAME)


class ProjectFolderDialog(ThemedDialog):
    def __init__(self, parent):
        super().__init__(parent, title="Where to keep your projects")

        self._home_folder = default_home_folder()
        # Escape and the window's close button leave this unchanged.
        self._choice = CHOICE_CLOSED

        self._id_home = wx.NewIdRef()
        self._id_browse = wx.NewIdRef()

        page = wx.BoxSizer(wx.VERTICAL)
        # The intro straight on the dialog and the controls in a panel: see
        # `add_paragraphs` for why, and `ThemedDialog` for the panel.
        add_paragraphs(
            self, page,
            "Claudio keeps your work with Claude in projects. A project is a "
            "folder for one piece of work, such as a website, a report or an "
            "app, holding the files Claude reads and writes for it.\n\n"
            "All your project folders go inside one main folder. Claudio "
            "lists what is in it on the Projects menu, so you can open any "
            "project from there, and new projects are made inside it.\n\n"
            "Claudio can create this main folder for you, or you can use a "
            "folder you already have. You can change it later under Project "
            "folder actions on the Projects menu.",
            wrap_dip=460, border=12)
        panel = wx.Panel(self)
        page.Add(panel, 0, wx.EXPAND | wx.TOP, 12)
        outer = wx.BoxSizer(wx.VERTICAL)

        self.shortcut_check = wx.CheckBox(
            panel, label=folder_links.SHORTCUT_LABEL)
        # Only where something can be pinned (`folder_links`).
        self.pin_check = (wx.CheckBox(panel, label=folder_links.PIN_LABEL)
                          if folder_links.PIN_LABEL else None)
        for check in (self.shortcut_check, self.pin_check):
            if check is not None:
                check.SetValue(True)
                outer.Add(check, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)

        # "Create" only when it would: after a reinstall the folder is
        # often there already. The path is left to the summary: read aloud,
        # it is a run of slashes.
        home_btn = wx.Button(
            panel, self._id_home,
            (f"&Use my existing {DEFAULT_FOLDER_NAME} folder"
             if os.path.isdir(self._home_folder) else
             f"&Create a folder called {DEFAULT_FOLDER_NAME} in my "
             f"{HOME_FOLDER}") + " (recommended)")
        browse_btn = wx.Button(
            panel, self._id_browse, "C&hoose a folder I already have...")

        for btn in (home_btn, browse_btn):
            outer.Add(btn, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)

        panel.SetSizer(outer)
        self.SetSizer(page)
        page.SetSizeHints(self)
        self.CentreOnParent()

        self.Bind(wx.EVT_BUTTON, self._on_home, id=self._id_home)
        self.Bind(wx.EVT_BUTTON, self._on_browse, id=self._id_browse)
        _escape_cancels(self)


    @property
    def home_folder(self):
        return self._home_folder

    @property
    def shortcut(self):
        return self.shortcut_check.GetValue()

    @property
    def pin(self):
        return self.pin_check is not None and self.pin_check.GetValue()

    def get_choice(self):
        """Return the chosen action token: CHOICE_HOME, CHOICE_BROWSE or
        CHOICE_CLOSED (Escape or the close button)."""
        return self._choice

    def _on_home(self, _event):
        self._choice = CHOICE_HOME
        self.EndModal(wx.ID_OK)

    def _on_browse(self, _event):
        self._choice = CHOICE_BROWSE
        self.EndModal(wx.ID_OK)


class OptionalFeaturesDialog(ThemedDialog):
    """The last onboarding step: voice input, the assistant and the Project
    Launcher, so none has to be found in App settings. Each checkbox starts
    as the feature is now: voice input on, the other two off. Escape changes
    nothing.

    VOICE INPUT STARTS TICKED. An off switch offered before anyone has seen a
    project window is unticked out of uncertainty rather than preference. It
    is offered at all because it needs a download before it works, which
    Continue then fetches in a window, instead of the voice key's first press
    answering with an offer."""

    def __init__(self, parent, voice_input_on, assistant_on, launcher_on,
                 voice_input_mb, assistant_mb, key_press, ask_voice=None):
        """`key_press` is the voice key's action, as in "double tap
        Control". `ask_voice(parent)`: asked on Continue with the assistant
        ticked, for `assistant_voice`; None from it, for Back, stays here."""
        super().__init__(parent, title="Optional features")
        self.voice_input_on = bool(voice_input_on)
        self.assistant_on = bool(assistant_on)
        self.launcher_on = bool(launcher_on)
        self._ask_voice = ask_voice
        self.assistant_voice = None

        page = wx.BoxSizer(wx.VERTICAL)
        # As in `ProjectFolderDialog`: the intro on the dialog, the controls
        # in a panel.
        add_paragraphs(
            self, page,
            "Choose the extras you want. Anything they need to download is "
            "fetched when you press Continue. You can change them later in "
            "App settings.",
            wrap_dip=460, border=12)
        panel = wx.Panel(self)
        page.Add(panel, 0, wx.EXPAND | wx.TOP, 12)
        outer = wx.BoxSizer(wx.VERTICAL)

        # The feature's name leads, as in App settings: a description alone
        # does not say what kind of thing is being switched on.
        input_label = "Voice &input: speak to Claudio instead of typing"
        input_about = (f"With a Claudio window in front, {key_press} and say "
                       "your message, and it goes in as if you had typed it. "
                       "Downloads speech recognition the first time, about "
                       f"{voice_input_mb} megabytes.")
        launcher_label = ("&Project Launcher: open projects from your phone or "
                          "the web")
        launcher_about = (f"Lets you start a project on this {COMPUTER} from the "
                          "Claude app. Needs Remote Control on your Claude "
                          f"account. Starts when you {SIGN_IN}, and "
                          f"the {COMPUTER} must stay awake.")
        assistant_label = ("Voice &Assistant: ask Claude something out loud "
                           "from anywhere")
        assistant_about = (f"From any app, {key_press} and start with Hey "
                           "Claudio, and what you say goes to the Voice "
                           "Assistant, even with no Claudio window open. It "
                           "is Claude, answering out loud, and you can ask "
                           "it to do things as well as answer questions, "
                           "such as look something up or work on a file. "
                           f"Starts when you {SIGN_IN}. Downloads speech "
                           "recognition the first time, about "
                           f"{assistant_mb} megabytes. "
                           f"{background.voice_choice_words()}")
        self.voice_input_check = self._feature(panel, outer,
                                               input_label,
                                               input_about,
                                               self.voice_input_on)
        self.assistant_check = self._feature(panel, outer,
                                             assistant_label,
                                             assistant_about,
                                             self.assistant_on)
        self.launcher_check = self._feature(panel, outer,
                                            launcher_label,
                                            launcher_about, self.launcher_on)

        buttons = wx.BoxSizer(wx.HORIZONTAL)
        # Not Finish: the permissions step and the summary follow.
        go_on = wx.Button(panel, wx.ID_OK, "&Continue")
        go_on.SetDefault()
        buttons.AddStretchSpacer()
        buttons.Add(go_on, 0, wx.ALL, 5)
        outer.Add(buttons, 0, wx.EXPAND | wx.ALL, 7)

        panel.SetSizer(outer)
        self.SetSizer(page)
        page.SetSizeHints(self)
        self.CentreOnParent()
        self.Bind(wx.EVT_BUTTON, self._on_finish, id=wx.ID_OK)
        _escape_cancels(self)

    def _feature(self, panel, sizer, label, about, value):
        # The description is the tooltip as well as visible text, the same as
        # App settings, so a screen reader reads it with the checkbox.
        check = wx.CheckBox(panel, label=label)
        check.SetValue(value)
        check.SetToolTip(about)
        sizer.Add(check, 0, wx.LEFT | wx.RIGHT | wx.TOP, 12)
        text = wx.StaticText(panel, label=about)
        text.Wrap(self.FromDIP(440))
        sizer.Add(text, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 12)
        return check

    def _on_finish(self, _event):
        if self._ask_voice is not None and self.assistant_check.GetValue():
            # Before the question opens, as Windows gives the focus back to
            # wherever it was: Back lands on the choice it is for changing,
            # and is read once.
            self.assistant_check.SetFocus()
            self.assistant_voice = self._ask_voice(self)
            if self.assistant_voice is None:
                return
        self.voice_input_on = self.voice_input_check.GetValue()
        self.assistant_on = self.assistant_check.GetValue()
        self.launcher_on = self.launcher_check.GetValue()
        self.EndModal(wx.ID_OK)
