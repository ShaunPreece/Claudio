"""App settings: every app-wide preference in one modal. The caller reads the
public attributes after ShowModal returns wx.ID_OK.

One tab per area: as a single page the settings are taller than a 1080 pixel
screen at 150% scaling. The dialog is a fixed width,
which also decides where the explanation boxes wrap, and as tall as its
tallest page up to a share of the screen. Over that, the pages scroll, so a
page that grows stays reachable instead of running off the screen. Every tab
shares the tallest page's height, so a long page makes every short one look
empty: keep pages a similar length by splitting one rather than letting it
grow.

Choices are dropdowns rather than radio groups, so each option is one Tab stop.
"""

import datetime

import wx
from wx.lib.scrolledpanel import ScrolledPanel

import background as background_switches
import features
import permissions
import remote_names
import settings
import sounds
import system_voices
from applog import log
from chat import detail as chat_detail
from selfdrive import choices as drive_choices
from selfupdate import phrases as update_phrases
from spoken import count_of
from system_names import (
    ASSISTANT_READERS,
    COMPUTER,
    OS_NAME,
    SHORTCUT_KEY,
    SIGN_IN,
    SYSTEM_VOICE,
    SYSTEM_VOICES,
)
from ui import window_chrome
from ui.assistant_voices import AssistantVoices
from ui.dark_mode import ThemedDialog
from ui.lists import Choice
from ui.notebooks import Notebook
from ui.paragraphs import set_wrapped
from ui.permission_setup import PermissionSetup
from voice import keys as voice_keys
from voice import kokoro
from voice import models as voice_models
from voice import trigger as voice_trigger


# wx.Choice index <-> background-mode string, in sounds' order.
_BG_MODES = list(sounds.BG_MODES)
_BG_LABELS = [{
    "normal": "Normal volume",
    "half": "Half volume",
    "silent": "Silent (no cues)",
}[mode] for mode in _BG_MODES]

# wx.Choice index <-> recognition model. Sizes are what the first download
# costs, which is what a user choosing between them needs to know.
_VOICE_MODELS = list(voice_models.MODELS)
_VOICE_MODEL_KINDS = {"base.en": "Faster", "small.en": "More accurate but slower"}
_VOICE_MODEL_LABELS = [
    f"{_VOICE_MODEL_KINDS[model]} (about {voice_models.DOWNLOAD_MB[model]} megabytes)"
    for model in _VOICE_MODELS
]


# wx.Choice index <-> tool detail level. Least shown first, the default.
_DETAILS = [chat_detail.RESPONSES, chat_detail.TOOL_LINES, chat_detail.FULL]
_DETAIL_LABELS = [
    "Responses only",
    "One line for each tool",
    "Everything, with tool output",
]


# wx.Choice index <-> theme string, in window_chrome's order.
_THEMES = list(window_chrome.THEME_CHOICES)
_THEME_LABELS = [{
    "system": f"Follow {OS_NAME}",
    "light": "Light",
    "dark": "Dark",
}[theme] for theme in _THEMES]


# The dialog's narrowest width in DIPs, which keeps the explanation boxes at a
# comfortable reading length. `_fit_to_screen` widens it to fit the tabs.
_WIDTH = 640
# The most of the screen's work area the dialog may take, each way.
_SCREEN_SHARE = 0.85


def _about_box(page, about, name):
    """The paragraph under a switch: its sizer and its control. Where
    `features.ABOUT_BOXES`, a read-only text box labelled `name`, made just
    after the static text that names it; SetName is wx's own and never
    reaches a reader. Otherwise static text, wrapped short for now so its
    length does not widen the dialog. Its height, or its wrap, is set by
    `fit_about_box` once the dialog's width is known."""
    sizer = wx.BoxSizer(wx.VERTICAL)
    if not features.ABOUT_BOXES:
        text = wx.StaticText(page, label=about)
        text.Wrap(page.FromDIP(_WIDTH // 2))
        sizer.Add(text, 0, wx.EXPAND)
        return sizer, text
    sizer.Add(wx.StaticText(page, label=name + ":"), 0, wx.BOTTOM, 4)
    text = wx.TextCtrl(page, value=about,
                       style=wx.TE_MULTILINE | wx.TE_READONLY)
    sizer.Add(text, 0, wx.EXPAND)
    return sizer, text


def set_about(box, about):
    """New text for a box `_about_box` made, then `fit_about_box`."""
    if isinstance(box, wx.StaticText):
        box.SetLabel(about)
    else:
        box.ChangeValue(about)
    fit_about_box(box)


def fit_about_box(box):
    """Make `box` exactly tall enough for its text at its current width, so
    no line is cut in half. EM_GETLINECOUNT counts the lines as the edit
    control has wrapped them, so the box must already have its final width.
    Static text is wrapped to that width instead."""
    if isinstance(box, wx.StaticText):
        width = box.GetContainingSizer().GetSize().width
        set_wrapped(box, box.GetLabel(), width)
        box.SetMinSize(wx.Size(-1, box.GetBestSize().height))
        return
    lines = max(1, box.GetNumberOfLines())
    border = box.GetSize().height - box.GetClientSize().height
    # The edit control's formatting rectangle starts a pixel or two below
    # the client edge, so a whole-line height alone clips the last line.
    height = lines * box.GetCharHeight() + border + box.FromDIP(4)
    box.SetMinSize(wx.Size(-1, height))


class SettingsDialog(ThemedDialog):
    def __init__(self, parent, sound_enabled, background_mode, speak_responses,
                 detail, show_thinking, stream_log, cue_states,
                 thinking_style, thinking_styles, on_preview_thinking=None,
                 focus_log=False, voice_text_log=False,
                 show_path_in_title=False, show_status_bar=True,
                 speak_sent=False,
                 theme="system",
                 drive_from_chat=True, drive_mode=drive_choices.SUPERVISED,
                 drive_voice=None,
                 drive_speed=settings.SELFDRIVE_SPEED.default,
                 projects_root=None, launcher_on=False, pc_name="",
                 assistant_on=False,
                 voice_input=True,
                 voice_model=None, assistant_voice=None, assistant_rate=0,
                 assistant_fresh_after=settings.ASSISTANT_FRESH_AFTER.default,
                 voice_key=voice_keys.DEFAULT,
                 lock_key=voice_keys.LOCK_DEFAULT,
                 lock_quiet_after=settings.LOCK_QUIET_AFTER.default,
                 lock_idle=settings.LOCK_IDLE.default,
                 lock_explain=True,
                 mic_quiet_after=settings.MIC_QUIET_AFTER.default,
                 mic_wait_for_speech=settings.MIC_WAIT_FOR_SPEECH.default,
                 update_at_start=settings.APP_UPDATE_AT_START.default,
                 update_last_checked=None, update_skipped=None,
                 reader_switches=()):
        super().__init__(parent, title="App settings",
                         style=wx.DEFAULT_DIALOG_STYLE)

        # Public results, read by the caller after ShowModal returns wx.ID_OK.
        self.sound_enabled = bool(sound_enabled)
        self.background_mode = background_mode if background_mode in _BG_MODES \
            else settings.BACKGROUND_AUDIO.default
        self.speak_responses = bool(speak_responses)
        self.detail = chat_detail.detail_level(detail)
        self.show_thinking = bool(show_thinking)
        self.stream_log = bool(stream_log)
        self.focus_log = bool(focus_log)
        self.voice_text_log = bool(voice_text_log)
        self.show_path_in_title = bool(show_path_in_title)
        self.show_status_bar = bool(show_status_bar)
        self.speak_sent = bool(speak_sent)
        self.drive_from_chat = bool(drive_from_chat)
        self.drive_mode = drive_mode if drive_mode in drive_choices.MODES \
            else drive_choices.SUPERVISED
        # None is the system default voice.
        self.drive_voice = drive_voice or None
        self.drive_speed = settings.SELFDRIVE_SPEED.checked(drive_speed)
        self.theme = theme if theme in _THEMES else settings.THEME.default
        self.launcher_on = bool(launcher_on)
        self.pc_name = pc_name or ""
        self.assistant_on = bool(assistant_on)
        self.voice_input = bool(voice_input)
        self.voice_model = settings.VOICE_MODEL.checked(voice_model)
        self.assistant_voice = assistant_voice or None
        # Asked once: both voice lists offer the installed system voices.
        self._windows_voices = system_voices.names()
        self.assistant_fresh_after = settings.ASSISTANT_FRESH_AFTER.checked(
            assistant_fresh_after)
        self.voice_key = voice_key
        self.lock_key = lock_key
        self.lock_quiet_after = settings.LOCK_QUIET_AFTER.checked(
            lock_quiet_after)
        self.lock_idle = settings.LOCK_IDLE.checked(lock_idle)
        self.lock_explain = bool(lock_explain)
        self.mic_quiet_after = settings.MIC_QUIET_AFTER.checked(
            mic_quiet_after)
        self.mic_wait_for_speech = settings.MIC_WAIT_FOR_SPEECH.checked(
            mic_wait_for_speech)
        self.assistant_rate = settings.ASSISTANT_RATE.checked(assistant_rate)
        # cue_states in: list of (key, label, value). On save this becomes the
        # dict {key: bool} the caller applies.
        self._cue_specs = list(cue_states)
        self.cue_states = {key: bool(val) for key, _label, val in self._cue_specs}
        # The same shape for the Advanced screen reader page.
        self._reader_specs = list(reader_switches)
        self.reader_switches = {key: bool(val)
                                for key, _label, val in self._reader_specs}
        # Thinking-cue style: list of (key, label); current key; and a callback
        # played as the user arrows through, so they hear each style live.
        self._thinking_specs = list(thinking_styles)
        self._thinking_keys = [key for key, _label in self._thinking_specs]
        self.thinking_style = thinking_style if thinking_style in \
            self._thinking_keys else (self._thinking_keys[0]
                                      if self._thinking_keys else None)
        self._on_preview_thinking = on_preview_thinking
        self.update_at_start = bool(update_at_start)
        # Read only, for the sentence under the checkbox.
        self._update_last_checked = update_last_checked
        self._update_skipped = update_skipped

        panel = self._panel = wx.Panel(self)
        outer = wx.BoxSizer(wx.VERTICAL)
        # Multiline: on a screen too narrow for the dialog's width, the tabs
        # wrap to a second row instead of hiding behind scroll arrows.
        self.notebook = Notebook(panel, style=wx.NB_MULTILINE)
        # Every page and explanation box, for `_fit_to_screen` to size.
        self._pages = []
        self._about_boxes = []

        # ---- General -----------------------------------------------------
        page, general = self._add_page("General")

        self.speak_check = wx.CheckBox(
            page, label="S&peak each reply aloud through your screen reader")
        self.speak_check.SetValue(self.speak_responses)
        general.Add(self.speak_check, 0, wx.ALL, 8)

        self.speak_sent_check = None
        if features.SPEAK_SENT:
            self.speak_sent_check = wx.CheckBox(
                page, label="Speak my sent &messages")
            self.speak_sent_check.SetValue(self.speak_sent)
            self.speak_sent_check.SetToolTip(
                "On, your screen reader reads each message back as you send "
                "it. Off, it says only that you are in a new, empty message "
                "box.")
            general.Add(self.speak_sent_check, 0,
                        wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        detail_label = wx.StaticText(
            page, label="Claude's tool calls in the conve&rsation:")
        general.Add(detail_label, 0, wx.LEFT | wx.RIGHT, 8)
        self.detail_choice = Choice(page, choices=_DETAIL_LABELS)
        self.detail_choice.SetSelection(_DETAILS.index(self.detail))
        general.Add(self.detail_choice, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        # Only matters below Everything (which always shows thinking), so it
        # sits indented beneath the level and greys out with it.
        self.thinking_check = wx.CheckBox(
            page, label="Still show Claude's thin&king")
        self.thinking_check.SetValue(self.show_thinking)
        indent = wx.BoxSizer(wx.HORIZONTAL)
        indent.AddSpacer(20)
        indent.Add(self.thinking_check)
        general.Add(indent, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        self.path_title_check = wx.CheckBox(
            page, label="Show full path in window &title")
        self.path_title_check.SetValue(self.show_path_in_title)
        general.Add(self.path_title_check, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        self.status_bar_check = wx.CheckBox(
            page, label="Show the status &bar")
        self.status_bar_check.SetValue(self.show_status_bar)
        general.Add(self.status_bar_check, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        theme_label = wx.StaticText(page, label="Colour t&heme:")
        general.Add(theme_label, 0, wx.LEFT | wx.RIGHT | wx.TOP, 8)
        self.theme_choice = Choice(page, choices=_THEME_LABELS)
        self.theme_choice.SetSelection(_THEMES.index(self.theme))
        general.Add(self.theme_choice, 0, wx.ALL, 8)

        # Claudio's own version, not Claude Code's. Only WHETHER it looks at
        # start is a setting: checking is automatic and installing never is,
        # and the Help menu's Check for Claudio updates is how a user asks
        # now. A StaticBox is a real accessible grouping, so the screen reader
        # announces what these two controls are about as focus enters them.
        update_box = wx.StaticBox(page, label="Claudio updates")
        updates = wx.StaticBoxSizer(update_box, wx.VERTICAL)
        self.update_at_start_check = wx.CheckBox(
            update_box, label="Check for updates when Clau&dio starts")
        self.update_at_start_check.SetValue(self.update_at_start)
        updates.Add(self.update_at_start_check, 0, wx.ALL, 6)
        status, self._update_status_box = self._about_box(
            update_box, self._update_status(), "Update status")
        updates.Add(status, 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 6)
        self.update_at_start_check.Bind(wx.EVT_CHECKBOX,
                                        self._on_update_at_start)
        general.Add(updates, 0, wx.EXPAND | wx.ALL, 8)

        # ---- Audio cues --------------------------------------------------
        page, audio = self._add_page("Audio cues")

        self.sound_check = wx.CheckBox(page, label="&Play sound cues")
        self.sound_check.SetValue(self.sound_enabled)
        audio.Add(self.sound_check, 0, wx.ALL, 8)

        # One checkbox per individual cue, so a user can keep, say, reply alerts
        # but drop the thinking cue. All greyed out when the master is off. A
        # StaticBox is a real accessible grouping: the screen reader announces
        # its name as focus enters it.
        which_box = wx.StaticBox(page, label="Which cues to play")
        which = wx.StaticBoxSizer(which_box, wx.VERTICAL)
        self._cue_checks = {}
        for key, label, value in self._cue_specs:
            chk = wx.CheckBox(which_box, label=label)
            chk.SetValue(bool(value))
            which.Add(chk, 0, wx.LEFT | wx.RIGHT | wx.TOP, 6)
            self._cue_checks[key] = chk
        which.AddSpacer(6)
        audio.Add(which, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)

        # Thinking-cue style: which sound the recurring "still working" tick uses.
        # Arrowing through it previews each one (see _on_style_choice).
        style_label = wx.StaticText(page, label="&Thinking cue style:")
        audio.Add(style_label, 0, wx.LEFT | wx.RIGHT | wx.TOP, 8)
        self.style_choice = Choice(
            page, choices=[label for _key, label in self._thinking_specs])
        if self.thinking_style in self._thinking_keys:
            self.style_choice.SetSelection(
                self._thinking_keys.index(self.thinking_style))
        audio.Add(self.style_choice, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        bg_label = wx.StaticText(
            page,
            label="&Volume of audio cues when Claudio is not in the foreground:")
        audio.Add(bg_label, 0, wx.LEFT | wx.RIGHT | wx.TOP, 8)
        self.bg_choice = Choice(page, choices=_BG_LABELS)
        self.bg_choice.SetSelection(_BG_MODES.index(self.background_mode))
        audio.Add(self.bg_choice, 0, wx.ALL, 8)

        if features.SELF_DRIVE:
            self._add_self_drive_page()

        # ---- Phone -------------------------------------------------------
        page, phone = self._add_page("Phone")

        self.launcher_check = wx.CheckBox(
            page, label="Start the Project Launcher when you "
            + SIGN_IN.replace(" in", " &in", 1))
        self.launcher_check.SetValue(self.launcher_on)
        phone.Add(self.launcher_check, 0, wx.ALL, 8)
        if projects_root:
            about = background_switches.LAUNCHER_ABOUT
        else:
            # The state leads, so it is also the tooltip below.
            about = (background_switches.launcher_state(self.launcher_on, False)
                     + "\n\n" + background_switches.LAUNCHER_NO_ROOT)
            self.launcher_check.Enable(self.launcher_on)
        self.launcher_check.SetToolTip(about.split("\n\n")[0])
        # A read-only text box, not static text: static text in a notebook
        # page is never focused, so a screen reader passes straight over it.
        phone.Add(self._about_box(page, about, "About the Project Launcher")[0],
                  0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        # Filled with the system's own name when none is set, rather than a hint,
        # which not every screen reader reads.
        pc_label = wx.StaticText(page, label=f"&Name of this {COMPUTER} on your phone:")
        phone.Add(pc_label, 0, wx.LEFT | wx.RIGHT | wx.TOP, 8)
        self.pc_name_text = wx.TextCtrl(
            page, value=self.pc_name or remote_names.windows_name())
        self.pc_name_text.SetToolTip(
            f"Ends the name of every Remote Control conversation from this {COMPUTER} "
            f"in the Code list, so two {COMPUTER}s are told apart. Left empty, it is "
            f"the name {OS_NAME} gives this {COMPUTER}. A change applies the next time Remote Control "
            "is turned on.")
        phone.Add(self.pc_name_text, 0, wx.EXPAND | wx.ALL, 8)

        # ---- Voice -------------------------------------------------------
        # What voice input and the Voice Assistant share: the key, the
        # microphone and recognition. The listen lock and the assistant's
        # own settings have tabs of their own.
        page, voice = self._add_page("Voice")
        self._voice_page = self.notebook.GetPageCount() - 1

        input_label = "S&peak to your Claudio projects"
        self.voice_input_check = wx.CheckBox(page, label=input_label)
        self.voice_input_check.SetValue(self.voice_input)
        voice.Add(self.voice_input_check, 0, wx.ALL, 8)
        input_about = (
            "Press the voice key and say what you want. The microphone "
            "closes when you stop talking, or when you press the key again. "
            "What you say is sent to the Claudio window in front as if you "
            "had typed it, so the reply is read by your screen reader. From "
            "another app it goes to the last project you spoke to, which "
            "reads its reply from there, or to a project running a Self "
            "Drive. Say \"talk to\" and a project's name "
            "to choose another. "
            f"Speech is recognised on this {COMPUTER}. Switching this on downloads "
            "the recognition model if it is not here yet, about "
            f"{voice_models.DOWNLOAD_MB[self.voice_model]} megabytes.")
        self.voice_input_check.SetToolTip(input_about)
        voice.Add(self._about_box(page, input_about,
                                  "About speaking into a window")[0], 0,
                  wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        (self.voice_key_choice, self.voice_mod_checks,
         self.voice_press_choice) = self._key_controls(
            page, voice, self.voice_key, voice_keys.VOICE,
            "Voice &key:", "Keys to hold for the combination",
            "Key to pr&ess with them:")

        quiet_label = wx.StaticText(
            page, label="Send what you said once you stop talkin&g for:")
        voice.Add(quiet_label, 0, wx.LEFT | wx.RIGHT | wx.TOP, 8)
        self.quiet_after_choice = Choice(
            page, choices=[_seconds_label(seconds, "Never, only the voice key")
                           for seconds
                           in settings.MIC_QUIET_AFTER.choices])
        self.quiet_after_choice.SetSelection(
            settings.MIC_QUIET_AFTER.choices.index(self.mic_quiet_after))
        self.quiet_after_choice.SetToolTip(
            "Choose a longer time if the microphone closes while you pause "
            "to think.")
        voice.Add(self.quiet_after_choice, 0, wx.ALL, 8)

        wait_label = wx.StaticText(
            page, label="If you press the voice key and sa&y nothing, close "
                        "the microphone after:")
        voice.Add(wait_label, 0, wx.LEFT | wx.RIGHT | wx.TOP, 8)
        self.wait_for_speech_choice = Choice(
            page, choices=[_seconds_label(seconds, "Never")
                           for seconds
                           in settings.MIC_WAIT_FOR_SPEECH.choices])
        self.wait_for_speech_choice.SetSelection(
            settings.MIC_WAIT_FOR_SPEECH.choices.index(
                self.mic_wait_for_speech))
        self.wait_for_speech_choice.SetToolTip(
            "Counted from when the microphone opens, so a voice key pressed "
            "by mistake does not leave it listening.")
        voice.Add(self.wait_for_speech_choice, 0, wx.ALL, 8)

        model_label = wx.StaticText(page, label="Speech &recognition:")
        voice.Add(model_label, 0, wx.LEFT | wx.RIGHT | wx.TOP, 8)
        self.voice_model_choice = Choice(page, choices=_VOICE_MODEL_LABELS)
        self.voice_model_choice.SetSelection(
            _VOICE_MODELS.index(self.voice_model))
        voice.Add(self.voice_model_choice, 0, wx.ALL, 8)

        # ---- Listen lock -------------------------------------------------
        page, lock = self._add_page("Listen lock")
        self._lock_page = self.notebook.GetPageCount() - 1

        lock_about = (
            "The listen lock keeps the microphone on, so you can talk to "
            "Claude without pressing a key each time. It's ideal for talking "
            "to a Claudio project when you're away from the computer.\n\n"
            "Use it only with headphones or a headset. Through speakers, "
            "Claude hears its own replies and can keep answering itself.\n\n"
            "What you say goes to the window that was in front when you "
            "turned it on. Say \"talk to\" and a project's name to switch to "
            "another open project, or \"talk to assistant\" for the "
            "Assistant.\n\n"
            "To turn it off, say \"stop listening\", press the voice key or "
            "the listen lock key, or stay quiet for the time set below.")
        lock.Add(self._about_box(page, lock_about, "About the listen lock")[0],
                 0, wx.EXPAND | wx.LEFT | wx.RIGHT | wx.TOP, 8)
        self.lock_explain_check = wx.CheckBox(
            page, label="E&xplain the listen lock each time it starts")
        self.lock_explain_check.SetValue(self.lock_explain)
        lock.Add(self.lock_explain_check, 0, wx.ALL, 8)
        (self.lock_key_choice, self.lock_mod_checks,
         self.lock_press_choice) = self._key_controls(
            page, lock, self.lock_key, voice_keys.LOCK,
            "L&isten lock key:",
            "Keys to hold for the listen lock combination",
            "Key to press &with them, for the listen lock:")

        lock_quiet_label = wx.StaticText(
            page, label="In the listen lock, send what you said af&ter a "
                        "pause of:")
        lock.Add(lock_quiet_label, 0, wx.LEFT | wx.RIGHT | wx.TOP, 8)
        self.lock_quiet_after_choice = Choice(
            page, choices=[_seconds_label(seconds, "")
                           for seconds
                           in settings.LOCK_QUIET_AFTER.choices])
        self.lock_quiet_after_choice.SetSelection(
            settings.LOCK_QUIET_AFTER.choices.index(
                self.lock_quiet_after))
        self.lock_quiet_after_choice.SetToolTip(
            "Choose a longer time if what you say is split into several "
            "messages while you pause to think.")
        lock.Add(self.lock_quiet_after_choice, 0, wx.ALL, 8)

        lock_idle_label = wx.StaticText(
            page, label="En&d the listen lock when nothing is said for:")
        lock.Add(lock_idle_label, 0, wx.LEFT | wx.RIGHT | wx.TOP, 8)
        self.lock_idle_choice = Choice(
            page, choices=[_fresh_after_label(minutes) for minutes
                           in settings.LOCK_IDLE.choices])
        self.lock_idle_choice.SetSelection(
            settings.LOCK_IDLE.choices.index(self.lock_idle))
        lock.Add(self.lock_idle_choice, 0, wx.ALL, 8)

        # ---- Voice Assistant ---------------------------------------------
        page, assistant = self._add_page("Voice Assistant")

        assistant_label = ("Voice Assistant: answer out &loud when you "
                           "start with Hey Claudio")
        self.assistant_check = wx.CheckBox(page, label=assistant_label)
        self.assistant_check.SetValue(self.assistant_on)
        assistant.Add(self.assistant_check, 0, wx.ALL, 8)
        assistant_about = (
            "The Voice Assistant answers in its own voice when what you say "
            "starts with Hey Claudio, as in \"Hey Claudio, what time is "
            "it?\", wherever you are. It also answers when there is no "
            "project to talk to, or once you say \"talk to the assistant\". "
            f"It starts whenever you {SIGN_IN}. "
            "It is the Assistant on the Projects menu, so "
            f"{SHORTCUT_KEY} Shift A shows the conversation and "
            "lets you carry it on by typing. It listens with the voice key "
            "on the Voice tab. Switching it on downloads speech recognition "
            "the first time, about "
            f"{voice_models.DOWNLOAD_MB[self.voice_model]} megabytes, and "
            f"the natural voice, another {kokoro.DOWNLOAD_MB}, if that is "
            f"the voice chosen below. {SYSTEM_VOICES}"
            + (" and your screen reader" if features.ASSISTANT_THROUGH_READER
               else "")
            + " need no download.")
        self.assistant_check.SetToolTip(assistant_about)
        assistant.Add(self._about_box(page, assistant_about,
                                      "About the Voice Assistant")[0], 0,
                      wx.EXPAND | wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)

        self._assistant_voices = AssistantVoices(
            self.assistant_voice, self._windows_voices,
            features.ASSISTANT_THROUGH_READER)
        speaks_label = wx.StaticText(page, label="Assistant speaks &with:")
        assistant.Add(speaks_label, 0, wx.LEFT | wx.RIGHT | wx.TOP, 8)
        self.assistant_speaks_choice = Choice(
            page, choices=self._assistant_voices.kind_labels)
        self.assistant_speaks_choice.SetSelection(
            self._assistant_voices.kind_index)
        self.assistant_speaks_choice.SetToolTip(
            "Natural voices are downloaded the first time, about "
            f"{kokoro.DOWNLOAD_MB} megabytes, and need a fast {COMPUTER} to "
            f"keep up. {SYSTEM_VOICES} are already on this {COMPUTER}"
            + (f", and your screen reader, {ASSISTANT_READERS}, speaks "
               "the answers itself, though moving around in another app "
               "stops them."
               if features.ASSISTANT_THROUGH_READER else "."))
        assistant.Add(self.assistant_speaks_choice, 0, wx.ALL, 8)

        assistant_voice_label = wx.StaticText(page, label="Assistant's v&oice:")
        assistant.Add(assistant_voice_label, 0, wx.LEFT | wx.RIGHT | wx.TOP, 8)
        self.assistant_voice_choice = Choice(page, choices=[])
        self._show_assistant_voices()
        assistant.Add(self.assistant_voice_choice, 0, wx.ALL, 8)

        rate_label = wx.StaticText(page, label="Assistant's speaking s&peed:")
        assistant.Add(rate_label, 0, wx.LEFT | wx.RIGHT | wx.TOP, 8)
        self.assistant_rate_spin = wx.SpinCtrl(
            page, min=-10, max=10, initial=self.assistant_rate)
        self.assistant_rate_spin.SetToolTip(
            "Minus 10 is slowest, 10 is fastest.")
        assistant.Add(self.assistant_rate_spin, 0, wx.ALL, 8)

        self.sample_button = wx.Button(page, label="Play s&ample")
        self.sample_button.SetToolTip(
            "Hear the assistant's voice at this speed. A natural voice takes "
            "a few seconds to start the first time.")
        assistant.Add(self.sample_button, 0, wx.ALL, 8)

        # Always enabled: a disabled button is skipped by Tab, and with it
        # the only sign that the files can be fetched from here. Pressed with
        # nothing missing, it says so.
        self.download_button = wx.Button(
            page, label="Download &missing voice files")
        self.download_button.SetToolTip(
            "Downloads the natural voice and the speech recognition "
            f"chosen on the Voice tab, if either is not on this {COMPUTER} yet, for "
            "example after a download failed.")
        assistant.Add(self.download_button, 0, wx.ALL, 8)
        self.download_button.Bind(wx.EVT_BUTTON, self._on_download)
        # Always enabled, as Download is, and for the same reason.
        self.remove_button = wx.Button(
            page, label="&Remove natural voice files")
        self.remove_button.SetToolTip(
            f"Frees about {kokoro.DOWNLOAD_MB} megabytes once the assistant "
            f"speaks in a {SYSTEM_VOICE}"
            + (" or through your screen reader."
               if features.ASSISTANT_THROUGH_READER else ".")
            + " Choosing a natural voice again downloads them again.")
        assistant.Add(self.remove_button, 0, wx.ALL, 8)
        self.remove_button.Bind(wx.EVT_BUTTON, self._on_remove)
        # Built on the first press, and again when the voice or speed changes.
        self._sample_speaker = None
        self._sample_choice = None

        fresh_label = wx.StaticText(
            page, label="Start a &new conversation after a quiet spell of:")
        assistant.Add(fresh_label, 0, wx.LEFT | wx.RIGHT | wx.TOP, 8)
        self.fresh_after_choice = Choice(
            page, choices=[_fresh_after_label(minutes) for minutes
                           in settings.ASSISTANT_FRESH_AFTER.choices])
        self.fresh_after_choice.SetSelection(
            settings.ASSISTANT_FRESH_AFTER.choices.index(
                self.assistant_fresh_after))
        self.fresh_after_choice.SetToolTip(
            "Your next request after this long without one starts a new "
            "conversation. Say \"new conversation\" to start one at any time.")
        assistant.Add(self.fresh_after_choice, 0, wx.ALL, 8)

        # ---- Advanced screen reader ---------------------------------------
        self._reader_checks = {}
        page, reader = self._add_page("Advanced screen reader")
        reader.Add(self._about_box(
            page, "These change how the conversation works with one screen "
            "reader. Leave them on unless an update to your screen reader "
            "makes a line read twice, or not at all.",
            "About these settings")[0], 0, wx.EXPAND | wx.ALL, 8)
        for key, label, value in self._reader_specs:
            check = wx.CheckBox(page, label=label)
            check.SetValue(bool(value))
            reader.Add(check, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
            self._reader_checks[key] = check

        # Only where the system asks (`permissions`): a Mac.
        self._permission_buttons = {}
        if permissions.NEEDED:
            self._add_permissions_page()

        # ---- Troubleshooting --------------------------------------------
        page, trouble = self._add_page("Troubleshooting")

        self.stream_check = wx.CheckBox(
            page, label="&Log message stream to a file")
        self.stream_check.SetValue(self.stream_log)
        trouble.Add(self.stream_check, 0, wx.ALL, 8)

        self.focus_check = wx.CheckBox(
            page, label="Log &focus changes to a file")
        self.focus_check.SetValue(self.focus_log)
        trouble.Add(self.focus_check, 0, wx.ALL, 8)

        self.voice_text_check = wx.CheckBox(
            page, label="Keep the &words of voice input and spoken approvals "
                        "in the voice log")
        self.voice_text_check.SetValue(self.voice_text_log)
        trouble.Add(self.voice_text_check, 0, wx.ALL, 8)

        outer.Add(self.notebook, 1, wx.EXPAND | wx.ALL, 10)

        # ---- Buttons -----------------------------------------------------
        btn_row = wx.BoxSizer(wx.HORIZONTAL)
        save_btn = wx.Button(panel, wx.ID_OK, "&Save")
        save_btn.SetDefault()
        cancel_btn = wx.Button(panel, wx.ID_CANCEL, "&Cancel")
        btn_row.AddStretchSpacer()
        btn_row.Add(save_btn, 0, wx.ALL, 5)
        btn_row.Add(cancel_btn, 0, wx.ALL, 5)
        outer.Add(btn_row, 0, wx.EXPAND | wx.RIGHT | wx.BOTTOM, 5)

        panel.SetSizer(outer)
        self._fit_to_screen()
        self.CentreOnParent()

        sync = lambda _event: self._sync_enabled()
        self.sound_check.Bind(wx.EVT_CHECKBOX, sync)
        self.detail_choice.Bind(wx.EVT_CHOICE, sync)
        if "thinking" in self._cue_checks:
            self._cue_checks["thinking"].Bind(wx.EVT_CHECKBOX, sync)
        self.style_choice.Bind(wx.EVT_CHOICE, self._on_style_choice)
        if features.SELF_DRIVE:
            self.drive_check.Bind(wx.EVT_CHECKBOX, sync)
        self.voice_input_check.Bind(wx.EVT_CHECKBOX, sync)
        self.assistant_check.Bind(wx.EVT_CHECKBOX, sync)
        self.voice_key_choice.Bind(wx.EVT_CHOICE, sync)
        self.lock_key_choice.Bind(wx.EVT_CHOICE, sync)
        self.assistant_speaks_choice.Bind(wx.EVT_CHOICE,
                                          self._on_speaks_choice)
        self.assistant_voice_choice.Bind(wx.EVT_CHOICE, self._on_voice_choice)
        self.sample_button.Bind(wx.EVT_BUTTON, self._on_play_sample)
        self.Bind(wx.EVT_BUTTON, self._on_save, id=wx.ID_OK)
        self.Bind(wx.EVT_WINDOW_DESTROY, self._on_destroy)

        self._sync_enabled()

    def _key_controls(self, page, sizer, key, role, label, group, press):
        """A key's list of kinds, then the checkboxes and key list that build
        a combination: (kind list, {modifier: checkbox}, key list).

        A combination is built from a checkbox per modifier and a list of
        keys, never a field that records the keys pressed: that swallows the
        keys a screen reader needs, and what was pressed cannot be heard
        back. The box's label names the group for the checkboxes."""
        kind_label = wx.StaticText(page, label=label)
        sizer.Add(kind_label, 0, wx.LEFT | wx.RIGHT | wx.TOP, 8)
        choice = Choice(page, choices=[voice_keys.KIND_LABELS[kind]
                                       for kind in role.kinds])
        choice.SetSelection(role.kinds.index(key.kind))
        choice.SetToolTip("Change it if another program already uses this "
                          "key.")
        sizer.Add(choice, 0, wx.ALL, 8)
        if len(role.kinds) == 1:
            # A Mac, where every key is a combination: a list of one is a
            # stop that says nothing.
            kind_label.Hide()
            choice.Hide()
        combo_box = wx.StaticBoxSizer(wx.VERTICAL, page, group)
        checks = {}
        for name, mod_label, _flag in voice_keys.MODIFIERS:
            check = wx.CheckBox(combo_box.GetStaticBox(), label=mod_label)
            check.SetValue(name in key.mods)
            combo_box.Add(check, 0, wx.ALL, 4)
            checks[name] = check
        sizer.Add(combo_box, 0, wx.EXPAND | wx.ALL, 8)
        press_label = wx.StaticText(page, label=press)
        sizer.Add(press_label, 0, wx.LEFT | wx.RIGHT | wx.TOP, 8)
        press_choice = Choice(page, choices=[
            voice_keys.key_label(name) for name in voice_keys.KEY_NAMES])
        chosen = key.key or role.default.key or voice_keys.DEFAULT_COMBINATION[1]
        press_choice.SetSelection(voice_keys.KEY_NAMES.index(chosen))
        sizer.Add(press_choice, 0, wx.ALL, 8)
        return choice, checks, press_choice

    # ---- Permissions -------------------------------------------------------

    def _add_permissions_page(self):
        """A button per permission, labelled with its name and whether it is
        given. Pressing one not given explains it and asks, as setup does
        (`permission_setup`); the labels follow what happened."""
        page, sizer = self._add_page("Permissions")
        sizer.Add(self._about_box(
            page, "macOS asks before Claudio can use some things. Each "
            "button says whether permission is granted. Press one not "
            "granted to hear why it is needed and grant it.",
            "About permissions")[0], 0, wx.EXPAND | wx.ALL, 8)
        for step in self._permission_steps():
            button = wx.Button(page, label=_permission_label(step))
            button.Bind(wx.EVT_BUTTON,
                        lambda _event, key=step.key: self._on_permission(key))
            sizer.Add(button, 0, wx.LEFT | wx.RIGHT | wx.BOTTOM, 8)
            self._permission_buttons[step.key] = button

    @staticmethod
    def _permission_steps():
        return permissions.every_step()

    def _on_permission(self, key):
        step = next(s for s in self._permission_steps() if s.key == key)
        if step.granted() is True:
            wx.MessageBox(
                f"Claudio already has {step.title}. To take it away, use "
                f"System Settings, Privacy and Security, {step.title}.",
                step.title, wx.OK, self)
            return
        PermissionSetup(self, [step], self._refresh_permissions,
                        alone=True).start()

    def _refresh_permissions(self):
        if not self:
            return
        for step in self._permission_steps():
            button = self._permission_buttons.get(step.key)
            label = _permission_label(step)
            # Relabelled only when it changed: the focused button's new
            # label is read aloud, which is the point once it has changed.
            if button and button.GetLabel() != label:
                button.SetLabel(label)

    def _about_box(self, page, about, name):
        """`_about_box` for this dialog, kept for `_fit_to_screen`."""
        sizer, text = _about_box(page, about, name)
        self._about_boxes.append(text)
        return sizer, text

    def _add_page(self, title):
        """Add a scrolling page to the notebook and return it with its sizer.

        ScrolledPanel scrolls a focused control into view, so Tab never moves
        focus onto something the user cannot see on a capped dialog.
        """
        page = ScrolledPanel(self.notebook)
        sizer = wx.BoxSizer(wx.VERTICAL)
        page.SetSizer(sizer)
        self.notebook.AddPage(page, title)
        self._pages.append(page)
        return page, sizer

    def _update_status(self):
        """Where Claudio's own update checking stands, for the checkbox it
        describes."""
        return update_phrases.settings_status(
            self.update_at_start_check.GetValue(),
            self._update_last_checked, self._update_skipped,
            datetime.date.today())

    def _fit_to_screen(self):
        """Fix the width, size each explanation box to its text at that
        width, then make the dialog as tall as its tallest page, capped to a
        share of the screen it is on. Over the cap, the pages scroll."""
        display = wx.Display.GetFromWindow(self.GetParent() or self)
        area = wx.Display(max(display, 0)).GetClientArea()
        cap = wx.Size(int(area.width * _SCREEN_SHARE),
                      int(area.height * _SCREEN_SHARE))
        pages = self._pages
        decoration = self.GetSize() - self.GetClientSize()
        width = min(max(self.FromDIP(_WIDTH),
                        self._panel.GetSizer().GetMinSize().width
                        + decoration.width), cap.width)

        # Wider until the tabs fit in one row, as far as the screen allows: a
        # second row of tabs is reordered by Windows whenever a tab in the
        # other row is chosen, so the tab just picked jumps under the pointer.
        self.SetSize(width, area.height)
        self._panel.Layout()
        step = self.FromDIP(20)
        while self.notebook.GetRowCount() > 1 and width + step <= cap.width:
            width += step
            self.SetSize(width, area.height)
            self._panel.Layout()

        # Laid out at the final width before the boxes are sized, because
        # where a box wraps decides how tall it has to be.
        for page in pages:
            page.Layout()
        for box in self._about_boxes:
            fit_about_box(box)

        for page in pages:
            page.SetMinSize(wx.Size(-1, page.GetSizer().GetMinSize().height))
        self.notebook.InvalidateBestSize()
        height = self._panel.GetSizer().GetMinSize().height + decoration.height
        if height > cap.height:
            for page in pages:
                page.SetMinSize(wx.DefaultSize)
            height = cap.height
        self.SetSize(width, height)
        self._panel.Layout()
        # After the final size: the scroll range is taken from each page's
        # contents as they are now laid out.
        for page in pages:
            page.SetupScrolling(scroll_x=False, rate_y=20)

    def _on_update_at_start(self, _event):
        """The status sentence follows the checkbox; its box is resized in
        case the new sentence wraps to a different number of lines."""
        set_about(self._update_status_box, self._update_status())
        self.notebook.GetCurrentPage().Layout()

    def _add_self_drive_page(self):
        page, drive = self._add_page("Self Drive")

        # The only way to turn Self Drive off. There is deliberately no
        # per-conversation switch: asking to drive is the permission, and a
        # run reads the task back before it touches anything, so a drive
        # started by mistake is announced and stoppable within seconds.
        self.drive_check = wx.CheckBox(
            page, label="Let Claude &drive apps when you ask it to")
        self.drive_check.SetValue(self.drive_from_chat)
        self.drive_check.SetToolTip(
            "On, asking Claude to operate or check an app lets it take the "
            "keyboard and mouse, saying every step out loud. Any key you "
            "press pauses it.")
        drive.Add(self.drive_check, 0, wx.ALL, 8)

        # Only the fallback: a request that says how to run ("ask me before
        # each step", "run it unattended") still overrides this.
        drive_mode_label = wx.StaticText(
            page, label="&When you do not say how, a drive runs as:")
        drive.Add(drive_mode_label, 0, wx.LEFT | wx.RIGHT | wx.TOP, 8)
        self.drive_mode_choice = Choice(
            page, choices=list(drive_choices.MODE_LABELS))
        self.drive_mode_choice.SetSelection(
            drive_choices.MODES.index(self.drive_mode))
        drive.Add(self.drive_mode_choice, 0, wx.ALL, 8)

        drive_voice_label = wx.StaticText(page, label="Self Drive's v&oice:")
        drive.Add(drive_voice_label, 0, wx.LEFT | wx.RIGHT | wx.TOP, 8)
        self._drive_voices = ([drive_choices.SYSTEM_DEFAULT_VOICE]
                              + self._windows_voices)
        if self.drive_voice and self.drive_voice not in self._drive_voices:
            # Uninstalled since it was chosen: kept, so saving does not
            # silently change it, and the narrator falls back if it cannot.
            self._drive_voices.append(self.drive_voice)
        self.drive_voice_choice = Choice(page, choices=self._drive_voices)
        self.drive_voice_choice.SetSelection(
            self._drive_voices.index(self.drive_voice) if self.drive_voice
            else 0)
        self.drive_voice_choice.SetToolTip(
            "Self Drive speaks in its own voice, not your screen reader's, so "
            "you can tell its announcements from the app being read to you. "
            "Pick one that sounds clearly different from your reader.")
        drive.Add(self.drive_voice_choice, 0, wx.ALL, 8)

        drive_speed_label = wx.StaticText(page, label="Self Drive's s&peed:")
        drive.Add(drive_speed_label, 0, wx.LEFT | wx.RIGHT | wx.TOP, 8)
        self.drive_speed_spin = wx.SpinCtrl(
            page, min=-10, max=10, initial=self.drive_speed)
        self.drive_speed_spin.SetToolTip("Minus 10 is slowest, 10 is fastest.")
        drive.Add(self.drive_speed_spin, 0, wx.ALL, 8)

    def _save_self_drive(self):
        self.drive_from_chat = self.drive_check.GetValue()
        self.drive_mode = drive_choices.MODES[self.drive_mode_choice.GetSelection()]
        voice = self._drive_voices[self.drive_voice_choice.GetSelection()]
        self.drive_voice = (None if voice == drive_choices.SYSTEM_DEFAULT_VOICE
                            else voice)
        self.drive_speed = self.drive_speed_spin.GetValue()

    def _sync_enabled(self):
        # The per-cue choices and background behaviour only matter when the
        # master sound-cues toggle is on; the thinking style also needs the
        # Thinking cue itself to be on.
        on = self.sound_check.GetValue()
        self.bg_choice.Enable(on)
        for chk in self._cue_checks.values():
            chk.Enable(on)
        thinking_on = on and (
            "thinking" not in self._cue_checks
            or self._cue_checks["thinking"].GetValue())
        self.style_choice.Enable(thinking_on)
        if features.SELF_DRIVE:
            self.drive_mode_choice.Enable(self.drive_check.GetValue())
        self.thinking_check.Enable(
            _DETAILS[self.detail_choice.GetSelection()] != chat_detail.FULL)
        # The key, the microphone and recognition serve both; the voice and
        # the conversation are the assistant's alone.
        listening = (self.voice_input_check.GetValue()
                     or self.assistant_check.GetValue())
        for control in (self.voice_key_choice, self.voice_model_choice,
                        self.quiet_after_choice, self.wait_for_speech_choice,
                        self.lock_key_choice, self.lock_explain_check,
                        self.lock_quiet_after_choice, self.lock_idle_choice):
            control.Enable(listening)
        assistant = self.assistant_check.GetValue()
        for control in (self.assistant_speaks_choice, self.sample_button,
                        self.fresh_after_choice):
            control.Enable(assistant)
        # A screen reader speaks in the voice and at the rate the user has
        # set in it.
        for control in (self.assistant_voice_choice, self.assistant_rate_spin):
            control.Enable(assistant and not self._assistant_voices.is_reader)
        combination = listening and (
            voice_keys.KINDS[self.voice_key_choice.GetSelection()]
            == voice_keys.COMBINATION)
        for control in (*self.voice_mod_checks.values(),
                        self.voice_press_choice):
            control.Enable(combination)
        lock_combination = listening and (
            voice_keys.LOCK_KINDS[self.lock_key_choice.GetSelection()]
            == voice_keys.COMBINATION)
        for control in (*self.lock_mod_checks.values(),
                        self.lock_press_choice):
            control.Enable(lock_combination)

    def _on_style_choice(self, _event):
        # Preview the highlighted style so the user hears it while choosing.
        idx = self.style_choice.GetSelection()
        if self._on_preview_thinking and 0 <= idx < len(self._thinking_keys):
            self._on_preview_thinking(self._thinking_keys[idx])

    def _show_assistant_voices(self):
        """The voices of what is chosen to speak."""
        self.assistant_voice_choice.Set(self._assistant_voices.voice_labels)
        self.assistant_voice_choice.SetSelection(
            self._assistant_voices.voice_index)

    def _on_speaks_choice(self, _event):
        self._assistant_voices.choose_kind(
            self.assistant_speaks_choice.GetSelection())
        self._show_assistant_voices()
        self._sync_enabled()

    def _on_voice_choice(self, _event):
        self._assistant_voices.choose_voice(
            self.assistant_voice_choice.GetSelection())

    def _chosen_voice(self):
        return self._assistant_voices.setting

    def _on_play_sample(self, _event):
        voice = self._chosen_voice()
        rate = self.assistant_rate_spin.GetValue()
        if kokoro.voice_from_setting(voice) and not kokoro.is_downloaded():
            wx.MessageBox(
                f"The natural voices are not on this {COMPUTER} yet. Download them "
                "with Download missing voice files, then play the sample.",
                "Play sample", wx.OK | wx.ICON_INFORMATION, self)
            return
        from voice.speaker import Speaker

        if self._sample_choice != (voice, rate):
            self._close_sample()
            self._sample_speaker = Speaker(voice, rate)
            self._sample_choice = (voice, rate)
        else:
            self._sample_speaker.silence()
        self._sample_speaker.say(
            "Hello. This is how the Voice Assistant sounds.")

    def _on_download(self, _event):
        """The voice and the model chosen in this dialog, saved or not: they
        are what the user is looking at."""
        from ui import voice_setup

        voice = self._chosen_voice()
        natural = kokoro.voice_from_setting(voice) is not None
        model = _VOICE_MODELS[self.voice_model_choice.GetSelection()]
        if voice_setup.run(self, natural, model,
                           "Downloaded. Everything voice needs is on this "
                           f"{COMPUTER}.") == voice_setup.NOT_NEEDED:
            wx.MessageBox(f"Everything voice needs is already on this {COMPUTER}.",
                          "Voice files", wx.OK | wx.ICON_INFORMATION, self)
        self.download_button.SetFocus()

    def _on_remove(self, _event):
        title = "Remove natural voice files"
        if not kokoro.has_files():
            wx.MessageBox(f"The natural voice is not on this {COMPUTER}.",
                          title, wx.OK | wx.ICON_INFORMATION, self)
        elif kokoro.voice_from_setting(self._chosen_voice()) is not None:
            wx.MessageBox(
                "The assistant's voice is a natural voice, which needs these "
                "files. "
                f"Choose a {SYSTEM_VOICE} first"
                + (" or your screen reader"
                   if features.ASSISTANT_THROUGH_READER else "")
                + ", then remove them.",
                title, wx.OK | wx.ICON_INFORMATION, self)
        elif wx.MessageBox(
                f"Remove the natural voice from this {COMPUTER}, about "
                f"{kokoro.DOWNLOAD_MB} megabytes? Choosing a natural voice "
                "later downloads it again.",
                title, wx.YES_NO | wx.ICON_QUESTION, self) == wx.YES:
            self._close_sample()
            try:
                kokoro.remove()
            except OSError as exc:
                log(f"settings: natural voice not removed: {exc!r}")
                wx.MessageBox(
                    "Some of the files are in use by the Voice Assistant, "
                    "which still has the natural voice loaded. Press OK to "
                    "save the voice you have chosen, then open App settings "
                    "and remove them again.",
                    title, wx.OK | wx.ICON_INFORMATION, self)
            else:
                wx.MessageBox("The natural voice is removed.", title,
                              wx.OK | wx.ICON_INFORMATION, self)
        self.remove_button.SetFocus()

    def _close_sample(self):
        if self._sample_speaker is not None:
            self._sample_speaker.close()
            self._sample_speaker = None
            self._sample_choice = None

    def _on_destroy(self, event):
        # Children's destroy events reach here too.
        if event.GetEventObject() is self:
            self._close_sample()
        event.Skip()

    def _chosen_voice_key(self):
        return self._chosen_key(voice_keys.VOICE, self.voice_key_choice,
                                self.voice_mod_checks, self.voice_press_choice)

    def _chosen_lock_key(self):
        return self._chosen_key(voice_keys.LOCK, self.lock_key_choice,
                                self.lock_mod_checks, self.lock_press_choice)

    @staticmethod
    def _chosen_key(role, choice, checks, press_choice):
        return voice_keys.make(
            role.kinds[choice.GetSelection()],
            [name for name, check in checks.items() if check.GetValue()],
            voice_keys.KEY_NAMES[press_choice.GetSelection()], role)

    def _voice_key_problem(self, voice_key, role=voice_keys.VOICE):
        """Why the chosen combination cannot be used, checked before anything
        is saved. While the listener is running, the background Claudio holds
        both saved keys, so asking the system about either would report
        Claudio itself as the other program. Either, since swapping the two
        gives each key the other's."""
        if not (self.voice_input_check.GetValue()
                or self.assistant_check.GetValue()):
            return ""
        if ((self.voice_input or self.assistant_on)
                and any(voice_key.same_as(saved)
                        for saved in (self.voice_key, self.lock_key))):
            return voice_key.problem()
        return voice_trigger.why_unavailable(voice_key, role)

    def _refuse_key(self, problem, title, choice, page):
        wx.MessageBox(problem, title, wx.OK | wx.ICON_WARNING, self)
        self.notebook.SetSelection(page)
        choice.SetFocus()

    def _on_save(self, event):
        voice_key = self._chosen_voice_key()
        problem = self._voice_key_problem(voice_key)
        if problem:
            self._refuse_key(problem, "Voice key", self.voice_key_choice,
                             self._voice_page)
            return
        lock_key = self._chosen_lock_key()
        problem = (self._voice_key_problem(lock_key, voice_keys.LOCK)
                   or voice_keys.clash(voice_key, lock_key))
        if problem:
            self._refuse_key(problem, "Listen lock key", self.lock_key_choice,
                             self._lock_page)
            return
        self.voice_key = voice_key
        self.lock_key = lock_key
        self.lock_quiet_after = settings.LOCK_QUIET_AFTER.choices[
            self.lock_quiet_after_choice.GetSelection()]
        self.lock_idle = settings.LOCK_IDLE.choices[
            self.lock_idle_choice.GetSelection()]
        self.lock_explain = self.lock_explain_check.GetValue()
        self.sound_enabled = self.sound_check.GetValue()
        self.background_mode = _BG_MODES[self.bg_choice.GetSelection()]
        self.speak_responses = self.speak_check.GetValue()
        self.detail = _DETAILS[self.detail_choice.GetSelection()]
        self.show_thinking = self.thinking_check.GetValue()
        self.stream_log = self.stream_check.GetValue()
        self.focus_log = self.focus_check.GetValue()
        self.voice_text_log = self.voice_text_check.GetValue()
        self.show_path_in_title = self.path_title_check.GetValue()
        self.show_status_bar = self.status_bar_check.GetValue()
        if self.speak_sent_check is not None:
            self.speak_sent = self.speak_sent_check.GetValue()
        if features.SELF_DRIVE:
            self._save_self_drive()
        self.theme = _THEMES[self.theme_choice.GetSelection()]
        self.update_at_start = self.update_at_start_check.GetValue()
        self.launcher_on = self.launcher_check.GetValue()
        # The system's own name is stored as no name, so it follows a rename.
        pc_name = self.pc_name_text.GetValue().strip()
        self.pc_name = "" if pc_name == remote_names.windows_name() else pc_name
        self.assistant_on = self.assistant_check.GetValue()
        self.voice_input = self.voice_input_check.GetValue()
        self.voice_model = _VOICE_MODELS[self.voice_model_choice.GetSelection()]
        self.assistant_voice = self._chosen_voice()
        self.assistant_rate = self.assistant_rate_spin.GetValue()
        self.assistant_fresh_after = settings.ASSISTANT_FRESH_AFTER.choices[
            self.fresh_after_choice.GetSelection()]
        self.mic_quiet_after = settings.MIC_QUIET_AFTER.choices[
            self.quiet_after_choice.GetSelection()]
        self.mic_wait_for_speech = settings.MIC_WAIT_FOR_SPEECH.choices[
            self.wait_for_speech_choice.GetSelection()]
        self.cue_states = {key: chk.GetValue()
                           for key, chk in self._cue_checks.items()}
        self.reader_switches = {key: chk.GetValue()
                                for key, chk in self._reader_checks.items()}
        idx = self.style_choice.GetSelection()
        if 0 <= idx < len(self._thinking_keys):
            self.thinking_style = self._thinking_keys[idx]
        event.Skip()  # let the dialog close with wx.ID_OK


def _permission_label(step):
    """"Microphone: permission granted", or "permission not granted", or
    "macOS does not say" where it will not and the user has not agreed in
    Claudio. Worded as a state: "allowed" on a button was heard as the
    action of allowing."""
    try:
        given = step.granted()
    except Exception as exc:  # noqa: BLE001 - logged; shown as not known
        log(f"permissions: {step.key} not read: {exc!r}", name="setup")
        given = None
    if given is None and step.agreed():
        given = True
    state = {True: "permission granted",
             False: "permission not granted"}.get(given, "macOS does not say")
    return f"{step.title}: {state}"


def _seconds_label(seconds, never):
    return f"{seconds} seconds" if seconds else never


def _fresh_after_label(minutes):
    if not minutes:
        return "Never"
    if minutes < 60:
        return count_of(minutes, "minute")
    return count_of(minutes // 60, "hour")
