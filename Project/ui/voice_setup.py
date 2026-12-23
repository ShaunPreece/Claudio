"""Downloading what voice needs, in a window that stays up until it is done:
the assistant's natural voice and the speech recognition model.

DONE IN THE WINDOW THE USER IS IN, rather than by the background Claudio when
it starts. The background is never in front, so the only way it can report a
download is to speak in its own voice, over whatever the screen reader is
reading in that window. A failure said that way is easily lost, and there is
nothing to read back.
"""

import wx

from applog import log
from system_names import COMPUTER, SYSTEM_VOICE
from ui.progress_dialog import ProgressDialog
from ui.worker import run_off_ui
from voice import kokoro, models


# What `run` returns.
NOT_NEEDED = "not needed"
READY = "ready"
NOT_READY = "not ready"

_FAILED = (
    f"The download did not finish. Check that this {COMPUTER} is connected to the "
    "internet, then try again. Until it finishes, the Voice Assistant uses a "
    f"{SYSTEM_VOICE}, and the voice key offers the speech recognition "
    "download. Download missing voice files, on the Voice Assistant tab "
    "of App settings, "
    "tries again later.")

_MB = 1024 * 1024


def bytes_needed(natural, model):
    """(voice bytes, speech recognition bytes) still to download, for a
    natural voice or not, and the speech recognition model `model`."""
    return (kokoro.bytes_to_download() if natural else 0,
            models.bytes_to_download(model))


def run(parent, natural, model, ready_heading):
    """Download whatever is missing. `natural`: a natural voice is chosen, so
    Kokoro is wanted. `ready_heading` is what the window says once everything
    is here. Returns NOT_NEEDED with no window when nothing is missing."""
    voice_bytes, model_bytes = bytes_needed(natural, model)
    if not voice_bytes + model_bytes:
        return NOT_NEEDED
    download = _Download(natural, model, model_bytes, voice_bytes,
                         ready_heading)
    dlg = ProgressDialog(
        parent, "Downloading voice files",
        f"Downloading {_what(voice_bytes, model_bytes)}, about "
        f"{round((voice_bytes + model_bytes) / _MB)} megabytes. This happens "
        "once.",
        "Download progress:", download.start, cancel_label="&Cancel")
    try:
        dlg.ShowModal()
    finally:
        dlg.stop.set()
        dlg.Destroy()
    return READY if download.ready else NOT_READY


class _Download:
    """The work behind the window, once for each attempt. The speech
    recognition model comes first: it is the smaller, and Hugging Face's
    client cannot be stopped part way, so a Cancel during it waits only for
    that much."""

    def __init__(self, natural, model, model_bytes, voice_bytes,
                 ready_heading):
        self.ready = False
        self._natural = natural
        self._model = model
        self._model_bytes = model_bytes
        self._total = model_bytes + voice_bytes
        self._ready_heading = ready_heading

    def start(self, dialog):
        run_off_ui(lambda: self._work(dialog),
                   lambda finished: self._done(dialog, finished),
                   lambda exc: self._failed(dialog, exc),
                   owner=dialog, name="voice-download")

    def _work(self, dialog):
        """True once everything is here, False when Cancel stopped it.
        Returned rather than raised: `run_off_ui` writes an exception to
        crash.log, and a cancel is no crash."""
        stop = dialog.stop
        if models.bytes_to_download(self._model):
            models.download(self._model, progress=lambda got: self._report(
                dialog, min(got, self._model_bytes)))
        if stop.is_set():
            return False
        if self._natural and kokoro.bytes_to_download():
            try:
                kokoro.download(
                    progress=lambda got: self._report(dialog,
                                                      self._model_bytes + got),
                    cancelled=stop.is_set)
            except kokoro.Cancelled:
                return False
        return True

    def _report(self, dialog, received):
        # A dead wx window is falsy, so a report after it has closed is
        # dropped rather than raised on.
        wx.CallAfter(lambda: dialog and dialog.progress(received,
                                                        self._total))

    def _done(self, dialog, finished):
        if not finished:
            return
        self.ready = True
        dialog.finish("Download complete", self._ready_heading, "&Continue",
                      complete=True)

    def _failed(self, dialog, exc):
        log(f"voice download failed: {exc!r}", name="voice")
        dialog.finish("Download failed", _FAILED, "&Close", complete=False,
                      retry=True)


def _what(voice_bytes, model_bytes):
    if voice_bytes and model_bytes:
        return "the natural voice and speech recognition"
    return "the natural voice" if voice_bytes else "speech recognition"
