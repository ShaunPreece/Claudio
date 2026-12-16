"""Every setting is read through its declaration in `settings`, so a missing
or spoiled value reads as the one default, and App settings saves the whole
dialog in one write."""

from types import SimpleNamespace

import settings
from voice import keys


def test_nothing_saved_reads_as_the_default():
    assert settings.SPEAK_RESPONSES.get() is True
    assert settings.SELFDRIVE_SPEED.get() == 3
    assert settings.PROJECTS_ROOT.get() is None


def test_a_value_of_the_wrong_kind_reads_as_the_default(saved_settings):
    saved_settings[settings.SPEAK_RESPONSES] = "no"
    saved_settings[settings.SELFDRIVE_SPEED] = "fast"
    saved_settings[settings.PC_NAME] = 7
    saved_settings[settings.WINDOW_SIZE] = "big"
    assert settings.SPEAK_RESPONSES.get() is True
    assert settings.SELFDRIVE_SPEED.get() == 3
    assert settings.PC_NAME.get() is None
    assert settings.WINDOW_SIZE.get() is None


def test_true_is_never_a_number():
    # bool is an int to isinstance, and "0 for never" must not read True.
    assert settings.SELFDRIVE_SPEED.checked(True) == 3
    assert settings.LOCK_IDLE.checked(False) == 30
    assert settings.LOCK_IDLE.checked(0) == 0


def test_a_choice_not_offered_reads_as_the_default(saved_settings):
    saved_settings[settings.LOCK_IDLE] = 45
    assert settings.LOCK_IDLE.get() == settings.LOCK_IDLE.default
    saved_settings[settings.LOCK_IDLE] = 120
    assert settings.LOCK_IDLE.get() == 120


def test_a_time_cleared_with_an_empty_string_reads_as_never(saved_settings):
    saved_settings[settings.APP_UPDATE_LAST_CHECKED] = ""
    assert settings.APP_UPDATE_LAST_CHECKED.get() == 0.0


def test_changing_a_default_that_was_read_changes_nothing_after_it():
    cache = settings.RESOLVED_MODEL_CACHE.get()
    cache["opus"] = "claude-opus-5-5"
    assert settings.RESOLVED_MODEL_CACHE.get() == {}


def test_several_settings_are_saved_in_one_write(saved_settings):
    settings.save({settings.SPEAK_RESPONSES: False, settings.PC_NAME: "Shed"})
    assert saved_settings.writes == [{"speak_responses": False,
                                      "pc_name": "Shed"}]


def test_one_read_serves_several_settings(saved_settings):
    saved_settings[settings.PC_NAME] = "Shed"
    saved = settings.read_all()
    saved_settings[settings.PC_NAME] = "Legion"
    assert settings.PC_NAME.get(saved) == "Shed"


# ---- App settings ----------------------------------------------------------

def _dialog(**chosen):
    """App settings as it is left at OK, with every setting it gives back."""
    values = dict(
        sound_enabled=True, background_mode="half", cue_states={"reply": True},
        thinking_style="heartbeat", speak_responses=False,
        detail="responses", show_thinking=True, show_path_in_title=False,
        show_status_bar=True, speak_sent=False, theme="system", stream_log=False, focus_log=False, voice_text_log=False,
        drive_from_chat=True, drive_mode="supervised", drive_voice=None,
        drive_speed=3, update_at_start=True, pc_name="",
        reader_switches={settings.ENTRY_LINE: True},
        assistant_fresh_after=30, lock_explain=True, voice_model="base.en",
        assistant_voice=None, assistant_rate=settings.ASSISTANT_RATE.default,
        voice_key=keys.DEFAULT,
        mic_quiet_after=3, mic_wait_for_speech=5, lock_key=keys.LOCK_DEFAULT,
        lock_quiet_after=3, lock_idle=30, launcher_on=False,
        assistant_on=False, voice_input=True)
    values.update(chosen)
    return SimpleNamespace(**values)


def _frame(monkeypatch, saved_settings):
    """The members `_save_app_settings` uses: building a real frame starts an
    engine. `lined_up` records the switches of each call to bring the
    background into line, and `writes_when_lined_up` how many settings writes
    had happened by then."""
    from ui import main_frame as frame_module
    from ui.main_frame import MainFrame

    reloaded = []
    monkeypatch.setattr(frame_module.background_switches, "reload_running",
                        lambda: reloaded.append(True))
    frame = SimpleNamespace(
        _theme_choice="system", lined_up=[], writes_when_lined_up=[],
        reloaded=reloaded,
        drive=SimpleNamespace(allowed=True, default_mode="supervised",
                              options=SimpleNamespace(), finish=lambda: None))
    for name in ("_apply_speak", "_apply_detail",
                 "_apply_show_thinking", "_apply_stream_log",
                 "_apply_focus_log", "_apply_show_path_in_title",
                 "_apply_show_status_bar", "_apply_theme"):
        setattr(frame, name, lambda _value: None)

    def bring_into_line(switches, report):
        frame.lined_up.append(switches)
        frame.writes_when_lined_up.append(len(saved_settings.writes))

    monkeypatch.setattr(frame_module.feature_switches, "bring_into_line",
                        bring_into_line)
    frame._background_report = lambda problem, note: None
    frame.save = lambda dlg: MainFrame._save_app_settings(frame, dlg)
    return frame


def test_app_settings_are_saved_in_one_write(saved_settings, monkeypatch):
    frame = _frame(monkeypatch, saved_settings)
    frame.save(_dialog(launcher_on=True, pc_name="Shed"))
    assert len(saved_settings.writes) == 1
    written = saved_settings.writes[0]
    assert written["speak_responses"] is False
    assert written["pc_name"] == "Shed"
    assert written["entry_line"] is True
    assert written["project_launcher"] is True
    assert written["voice_key"] == keys.DEFAULT.kind
    assert written["show_status_bar"] is True
    assert written["speak_sent"] is False
    # Saved before the background is brought into line, which reads them.
    assert [change.after for change in frame.lined_up] == [(True, False, True)]
    assert frame.writes_when_lined_up == [1]


def test_a_voice_change_alone_reloads_the_running_background(
        saved_settings, monkeypatch):
    frame = _frame(monkeypatch, saved_settings)
    frame.save(_dialog())
    assert frame.reloaded == [] and frame.lined_up == []
    frame.save(_dialog(lock_idle=60))
    assert frame.reloaded == [True] and frame.lined_up == []


def test_a_hidden_status_bar_is_still_written_and_read_back(app):
    """The status report reads the bar's fields, so hiding the bar must keep
    them current."""
    import wx

    from ui.main_frame import MainFrame

    frame = wx.Frame(None)
    try:
        bar = frame.CreateStatusBar(2)
        MainFrame._apply_show_status_bar(frame, False)
        bar.SetStatusText("Ready", 0)
        assert not bar.IsShown()
        assert bar.GetStatusText(0) == "Ready"
        MainFrame._apply_show_status_bar(frame, True)
        assert bar.IsShown()
    finally:
        frame.Destroy()
