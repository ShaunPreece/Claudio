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
from voice import kokoro, models


# ---- the certificate check --------------------------------------------------

def test_downloads_have_windows_check_the_certificate():
    """Python's own check fails on a new PC, whose certificate store Windows
    fills only when Windows itself checks a certificate."""
    import truststore

    assert isinstance(tls.context(), truststore.SSLContext)


# ---- the natural voice's files ---------------------------------------------

class _Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        self.close()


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
        return _Response(blobs[url.rsplit("/", 1)[1]])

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

    def download():
        raise OSError("no network")

    monkeypatch.setattr(kokoro, "download", download)
    speaker = speaker_module.Speaker(None)
    try:
        assert settle(lambda: any("could not be downloaded" in line
                                  for line in windows.spoken))
        assert any("Download missing voice files" in line
                   for line in windows.spoken)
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

    def call(assistant, voice_input, first_run=False):
        return feature_switches.set_up_voice(
            None, assistant, voice_input, None, "base.en", keys.DEFAULT,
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
    download = voice_setup._Download(True, "base.en", 10, 10, "Ready.")
    assert download._work(dialog) is False
    download._done(dialog, False)
    assert download.ready is False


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
