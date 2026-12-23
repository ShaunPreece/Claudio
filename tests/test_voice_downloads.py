"""Downloading what voice needs and switching it on: the certificate check,
the files' progress and cancelling, the window that holds the user while it
runs, and when the background starts. Nothing is fetched from the network."""

import hashlib
import io
import os
import threading
from types import SimpleNamespace

import pytest

import background
import settings
import tls
from helpers import settle, windows_only
from system_names import SIGN_IN
from voice import kokoro, models


# ---- the certificate check --------------------------------------------------

def test_downloads_have_windows_check_the_certificate():
    """Python's own check fails on a new PC, whose certificate store Windows
    fills only when Windows itself checks a certificate."""
    import truststore

    assert isinstance(tls.context(), truststore.SSLContext)


# ---- the natural voice's files ---------------------------------------------

@pytest.fixture
def voice_files(monkeypatch, tmp_path):
    """Two small files in place of Kokoro's, served by a fake urlopen that
    records the context it was given."""
    blobs = {"a.onnx": b"x" * (3 << 20), "b.bin": b"y" * (1 << 20)}
    monkeypatch.setattr(kokoro, "FILES", {
        name: (hashlib.sha256(data).hexdigest(), len(data))
        for name, data in blobs.items()})
    monkeypatch.setattr(kokoro, "folder", lambda: str(tmp_path))
    contexts = []

    def urlopen(url, timeout, context):
        contexts.append(context)
        return io.BytesIO(blobs[url.rsplit("/", 1)[1]])

    monkeypatch.setattr(kokoro.urllib.request, "urlopen", urlopen)
    return SimpleNamespace(blobs=blobs, folder=tmp_path, contexts=contexts)


def test_the_voice_downloads_with_progress_through_the_windows_check(
        voice_files):
    total = kokoro.bytes_to_download()
    seen = []
    kokoro.download(progress=seen.append)
    assert kokoro.is_downloaded()
    assert seen[-1] == total == 4 << 20
    assert seen == sorted(seen)
    assert voice_files.contexts == [tls.context()] * 2
    assert kokoro.bytes_to_download() == 0


def test_a_cancelled_download_leaves_nothing_half_written(voice_files):
    with pytest.raises(kokoro.Cancelled):
        kokoro.download(cancelled=lambda: True)
    assert os.listdir(voice_files.folder) == []


def test_removing_the_voice_deletes_its_files_and_partial_ones(voice_files):
    kokoro.download()
    (voice_files.folder / "a.onnx.123.part").write_bytes(b"z")
    (voice_files.folder / "unrelated.txt").write_bytes(b"kept")
    assert kokoro.has_files()
    kokoro.remove()
    assert not kokoro.has_files()
    assert kokoro.bytes_to_download() == sum(map(len,
                                                 voice_files.blobs.values()))
    assert (voice_files.folder / "unrelated.txt").exists()


def test_a_file_that_will_not_go_is_reported_after_the_rest_have_gone(
        voice_files, monkeypatch):
    kokoro.download()
    real_remove = kokoro.os.remove

    def remove(path):
        if path.endswith("b.bin"):
            raise PermissionError("in use")
        real_remove(path)

    monkeypatch.setattr(kokoro.os, "remove", remove)
    with pytest.raises(OSError):
        kokoro.remove()
    assert not (voice_files.folder / "a.onnx").exists()


def test_a_corrupt_file_is_never_kept(voice_files, monkeypatch):
    name = next(iter(kokoro.FILES))
    monkeypatch.setitem(kokoro.FILES, name, ("0" * 64, kokoro.FILES[name][1]))
    with pytest.raises(OSError):
        kokoro.download()
    assert os.listdir(voice_files.folder) == []


# ---- the speech recognition model -------------------------------------------

def test_the_speech_model_reports_the_bytes_in_its_folder(monkeypatch,
                                                         tmp_path):
    import faster_whisper.utils

    monkeypatch.setattr(models, "model_path", lambda name: str(tmp_path))
    reported = threading.Event()
    seen = []

    def progress(size):
        seen.append(size)
        if size >= 1000:
            reported.set()

    def download_model(name, output_dir):
        with open(os.path.join(output_dir, "model.bin"), "wb") as out:
            out.write(b"z" * 1000)
        # Held open until the progress thread has seen the bytes.
        reported.wait(5)

    monkeypatch.setattr(faster_whisper.utils, "download_model",
                        download_model)
    models.download("base.en", progress=progress)
    assert 1000 in seen


# ---- the speaker -----------------------------------------------------------

class _Channel:
    name = "fake"
    stops_by_poll = False
    takes_volume = False

    def __init__(self):
        self.spoken = []

    def speak(self, text, poll=None):
        self.spoken.append(text)

    def silence(self):
        pass

    def close(self):
        pass


class _Natural(_Channel):
    playing = False

    def __init__(self, *_args):
        super().__init__()

    def speak(self, text, poll=None, volume=1.0):
        self.spoken.append(text)

    def prepare(self):
        pass


@windows_only
def test_a_voice_downloaded_by_app_settings_is_used_without_a_restart(
        monkeypatch):
    from voice import speaker as speaker_module

    windows = _Channel()
    on_disk = {"yes": False}
    monkeypatch.setattr(speaker_module.channels, "system_voice",
                        lambda *_a, **_k: windows)
    monkeypatch.setattr(kokoro, "KokoroChannel", _Natural)
    monkeypatch.setattr(kokoro, "is_downloaded", lambda: on_disk["yes"])

    def download(**_kwargs):
        pytest.fail("the speaker downloaded the natural voice itself")

    monkeypatch.setattr(kokoro, "download", download)
    speaker = speaker_module.Speaker(None)
    try:
        speaker.say("First.")
        assert settle(lambda: any("Download missing voice files" in line
                                  for line in windows.spoken))
        assert any("not on this" in line for line in windows.spoken)
        on_disk["yes"] = True
        speaker.say("Hello.")
        assert settle(lambda: speaker._natural.spoken == ["Hello."])
    finally:
        speaker.close()


# ---- switching the assistant on ---------------------------------------------

def test_the_ready_line_is_not_asked_for_when_the_window_said_it():
    changes = background.switch_changes(False, True, True, announce=False)
    assert settings.VOICE_WELCOME not in changes
    changes = background.switch_changes(False, True, True)
    assert changes[settings.VOICE_WELCOME] is True


def test_the_assistant_note_matches_what_the_window_said():
    from ui import feature_switches

    told = feature_switches.change(False, True, None, True)
    assert "is on" in told.note
    assert "you will hear" not in told.note
    untold = feature_switches.change(False, True)
    assert "you will hear when it is ready" in untold.note
    # As the system says it: a Mac is logged in to.
    assert f"whenever you {SIGN_IN}." in told.note
    assert f"whenever you {SIGN_IN}." in untold.note


@pytest.fixture
def set_up_voice(monkeypatch):
    """`feature_switches.set_up_voice` with the download window replaced:
    each opening is recorded as (natural voice wanted, ready line). Returns
    whether the window told the user how to use the assistant."""
    from ui import feature_switches
    from voice import keys

    opened = []

    def run(_parent, natural, _model, ready):
        opened.append((natural, ready))
        return feature_switches.voice_setup.READY

    monkeypatch.setattr(feature_switches.voice_setup, "run", run)

    def call(assistant, voice_input, first_run=False,
             voice=kokoro.setting_for(kokoro.DEFAULT_VOICE)):
        return feature_switches.set_up_voice(
            None, assistant, voice_input, voice, "base.en", keys.DEFAULT,
            first_run).told

    call.opened = opened
    return call


def test_saving_with_voice_features_already_on_opens_no_window(
        saved_settings, set_up_voice):
    saved_settings[settings.ASSISTANT] = True
    saved_settings[settings.VOICE_INPUT] = True
    assert set_up_voice(True, True) is False
    assert set_up_voice.opened == []


def test_onboarding_fetches_speech_recognition_for_voice_input_left_on(
        set_up_voice):
    """Voice input is on by default, so it is never switched on: onboarding
    is what asks for its download."""
    assert set_up_voice(False, True, first_run=True) is False
    [(natural, ready)] = set_up_voice.opened
    assert natural is False
    assert "Claudio window in front" in ready
    assert "Voice Assistant" not in ready


def test_switching_the_assistant_on_fetches_its_voice_too(saved_settings,
                                                          set_up_voice):
    saved_settings[settings.VOICE_INPUT] = True
    assert set_up_voice(True, True) is True
    [(natural, ready)] = set_up_voice.opened
    assert natural is True
    assert "Voice Assistant starts when you press Continue" in ready
    # Without it the words go to an open project.
    assert "start with Hey Claudio" in ready


@pytest.mark.parametrize("voice", [kokoro.WINDOWS_DEFAULT,
                                   kokoro.SCREEN_READER])
def test_a_voice_that_needs_no_files_downloads_none(saved_settings,
                                                    set_up_voice, voice):
    set_up_voice(True, False, voice=voice)
    [(natural, _ready)] = set_up_voice.opened
    assert natural is False


def test_the_voice_is_asked_for_only_until_one_is_chosen(saved_settings):
    from ui import feature_switches

    assert feature_switches.voice_question() is feature_switches.ask_voice
    saved_settings[settings.ASSISTANT_VOICE] = kokoro.SCREEN_READER
    assert feature_switches.voice_question() is None


def test_apply_saves_the_chosen_voice(saved_settings, monkeypatch):
    from ui import feature_switches

    monkeypatch.setattr(feature_switches.voice_setup, "run",
                        lambda *_a: feature_switches.voice_setup.NOT_NEEDED)
    monkeypatch.setattr(feature_switches, "bring_into_line",
                        lambda *_a, **_k: None)
    feature_switches.apply(None, False, True, voice_input=False,
                           voice=kokoro.SCREEN_READER)
    saved = settings.read_all()
    assert settings.ASSISTANT.get(saved)
    assert settings.ASSISTANT_VOICE.get(saved) == kokoro.SCREEN_READER


def test_the_voice_question_offers_the_screen_reader_only_where_it_can_speak(
        monkeypatch):
    from ui import feature_switches

    monkeypatch.setattr(feature_switches.features,
                        "ASSISTANT_THROUGH_READER", True)
    values = [value for value, _l in feature_switches.voice_choices()]
    assert values[-1] == kokoro.SCREEN_READER
    assert kokoro.WINDOWS_DEFAULT in values
    monkeypatch.setattr(feature_switches.features,
                        "ASSISTANT_THROUGH_READER", False)
    values = [value for value, _l in feature_switches.voice_choices()]
    assert kokoro.SCREEN_READER not in values


def test_nothing_missing_opens_no_window(monkeypatch):
    from ui import voice_setup

    monkeypatch.setattr(voice_setup.kokoro, "bytes_to_download", lambda: 0)
    monkeypatch.setattr(voice_setup.models, "bytes_to_download",
                        lambda _model: 0)
    monkeypatch.setattr(voice_setup, "ProgressDialog", None)
    assert voice_setup.run(None, True, "base.en", "Ready.") == \
        voice_setup.NOT_NEEDED



@pytest.mark.parametrize("stopped_in", ["models", "kokoro"])
def test_a_cancelled_download_is_not_a_crash(monkeypatch, stopped_in):
    """Cancel ends the work with an answer, not an exception, which
    `run_off_ui` would write to crash.log."""
    from ui import voice_setup

    dialog = SimpleNamespace(stop=threading.Event())

    def models_download(_model, progress):
        if stopped_in == "models":
            dialog.stop.set()

    def kokoro_download(progress, cancelled):
        dialog.stop.set()
        raise kokoro.Cancelled()

    monkeypatch.setattr(voice_setup.models, "bytes_to_download",
                        lambda _model: 10)
    monkeypatch.setattr(voice_setup.models, "download", models_download)
    monkeypatch.setattr(voice_setup.kokoro, "bytes_to_download", lambda: 10)
    monkeypatch.setattr(voice_setup.kokoro, "download", kokoro_download)
    download = voice_setup._Download(True, "base.en", "Ready.")
    assert download._work(dialog) is False
    download._done(dialog, False)
    assert download.ready is False


def test_a_retry_is_measured_against_what_is_still_missing(voice_files,
                                                           monkeypatch):
    from ui import voice_setup

    monkeypatch.setattr(voice_setup.models, "bytes_to_download",
                        lambda _model: 0)
    monkeypatch.setattr(voice_setup, "log", lambda *_a, **_k: None)
    monkeypatch.setattr(voice_setup.wx, "CallAfter", lambda work: work())
    finished, reports = {}, []
    dialog = SimpleNamespace(
        stop=threading.Event(),
        progress=lambda *report: reports.append(report),
        finish=lambda *_a, **options: finished.update(options))
    download = voice_setup._Download(True, "base.en", "Ready.")
    assert "about 4 megabytes" in download.heading()
    # The first attempt gets the model file and fails on the voices.
    (voice_files.folder / "a.onnx").write_bytes(voice_files.blobs["a.onnx"])
    download._failed(dialog, OSError("offline"))
    assert "about 1 megabytes" in finished["retry_heading"]
    assert download._work(dialog) is True
    assert reports == [(1 << 20, 1 << 20)]


# ---- the progress window ----------------------------------------------------

wx = pytest.importorskip("wx")


@pytest.fixture
def window(app, no_focus):
    from ui.progress_dialog import ProgressDialog

    started = []
    made = []

    def make(**options):
        dialog = ProgressDialog(None, "Working", "Doing it.", "Progress:",
                                started.append, **options)
        dialog.said = []
        dialog.steps.say = lambda sentence, kind=None: dialog.said.append(
            sentence)
        dialog.steps.change = lambda show, then=None: show(dialog)
        dialog.ended = []
        dialog.EndModal = dialog.ended.append
        made.append(dialog)
        return dialog

    make.started = started
    yield make
    for dialog in made:
        dialog.Destroy()


def test_each_quarter_is_said_and_the_bar_waits_for_the_end(window):
    dialog = window(cancel_label="&Cancel")
    dialog.progress(30, 100)
    dialog.progress(60, 100)
    assert dialog.said == ["25 percent.", "50 percent."]
    dialog.progress(130, 100)
    assert dialog.gauge.GetValue() == 99
    dialog.finish("Done", "All done.", "&Continue", complete=True)
    assert dialog.gauge.GetValue() == 100
    assert dialog.said[-1] == "All done."
    assert dialog.button.GetLabel() == "&Continue"


def test_cancel_stops_the_work_and_ends_the_window(window):
    dialog = window(cancel_label="&Cancel")
    stop = dialog.stop
    dialog._on_button(None)
    assert stop.is_set()
    assert dialog.ended == [wx.ID_CANCEL]


def test_work_that_cannot_stop_cannot_be_closed_until_it_ends(window):
    dialog = window(still="installing")
    assert not dialog.button.IsShown()
    # With no button there must still be a tab stop: a dialog panel with none
    # sends Windows' search for the next control into an endless loop at the
    # next Tab or arrow key.
    assert dialog.status.IsShown() and dialog.status.AcceptsFocus()
    # The opening sentence is static text, read in full as the window opens;
    # the box holds the last line said.
    assert dialog.heading.GetLabel() == "Doing it."
    assert dialog.status.GetValue() == "Starting."
    event = wx.CloseEvent(wx.wxEVT_CLOSE_WINDOW)
    event.SetCanVeto(True)
    dialog._on_close(event)
    assert event.GetVeto()


def test_try_again_runs_the_work_once_more_in_the_same_window(window):
    dialog = window(cancel_label="&Cancel")
    dialog.finish("Failed", "It failed.", "&Close", complete=False,
                  retry=True)
    first_stop = dialog.stop
    dialog._again()
    assert dialog.running
    assert dialog.stop is not first_stop
    assert dialog.said[-1] == "Doing it."
    assert window.started[-1] is dialog


def test_try_again_opens_with_the_heading_it_was_given(window):
    dialog = window(cancel_label="&Cancel")
    dialog.finish("Failed", "It failed.", "&Close", complete=False,
                  retry=True, retry_heading="Doing the rest.")
    dialog._again()
    assert dialog.said[-1] == "Doing the rest."


# ---- when the background starts ----------------------------------------------

@pytest.mark.parametrize("installed, onboarded, starts", [
    (False, True, False),
    (True, False, False),
    (True, True, True),
])
def test_the_background_waits_for_claude_code_and_onboarding(
        monkeypatch, installed, onboarded, starts):
    """Before both, voice input has nothing to speak into, and a background
    started before the install believes Claude Code is missing."""
    from ui import sign_in

    started = []
    monkeypatch.setattr(sign_in.updater, "is_installed", lambda: installed)
    monkeypatch.setattr(sign_in, "onboarding_needed", lambda: not onboarded)
    monkeypatch.setattr(sign_in.background, "start_for_window",
                        lambda: started.append(True))
    sign_in.start_background()
    assert started == ([True] if starts else [])


@pytest.mark.parametrize("assistant_on, voice, on_disk, outcome, offered", [
    (True, kokoro.setting_for("af_heart"), False, "not needed", True),
    # The switch-on window has already fetched it, or tried to.
    (True, kokoro.setting_for("af_heart"), False, "ready", False),
    (True, kokoro.setting_for("af_heart"), True, "not needed", False),
    (True, kokoro.SCREEN_READER, False, "not needed", False),
    (False, kokoro.setting_for("af_heart"), False, "not needed", False),
])
def test_saving_a_natural_voice_not_on_disk_offers_its_download(
        monkeypatch, assistant_on, voice, on_disk, outcome, offered):
    from ui import feature_switches

    asked, ran = [], []
    monkeypatch.setattr(kokoro, "is_downloaded", lambda: on_disk)
    monkeypatch.setattr(feature_switches.wx, "MessageBox",
                        lambda *_a, **_k: asked.append(1) or
                        feature_switches.wx.YES)
    monkeypatch.setattr(feature_switches.voice_setup, "run",
                        lambda *a: ran.append(a[1]))
    setup = feature_switches.VoiceSetup(outcome, False)
    assert feature_switches.offer_natural_voice(
        None, assistant_on, voice, "base.en", setup) is offered
    assert bool(asked) is offered
    assert ran == ([True] if offered else [])


# ---- the sample in App settings ---------------------------------------------

def test_the_sample_plays_again_after_the_natural_voice_is_removed(
        build_settings, monkeypatch):
    from ui import settings_dialog
    from voice import speaker as speaker_module

    said = []

    class Speaker:
        def __init__(self, _voice, _rate):
            self.closed = False

        def say(self, text):
            assert not self.closed
            said.append(text)

        def silence(self):
            pass

        def close(self):
            self.closed = True

    monkeypatch.setattr(speaker_module, "Speaker", Speaker)
    monkeypatch.setattr(settings_dialog.wx, "MessageBox",
                        lambda *_a, **_k: wx.YES)
    monkeypatch.setattr(settings_dialog.kokoro, "has_files", lambda: True)
    monkeypatch.setattr(settings_dialog.kokoro, "remove", lambda: None)
    dialog = build_settings()
    monkeypatch.setattr(dialog, "_chosen_voice",
                        lambda: kokoro.WINDOWS_DEFAULT)
    dialog._on_play_sample(None)
    dialog._on_remove(None)
    dialog._on_play_sample(None)
    assert len(said) == 2
