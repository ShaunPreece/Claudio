"""The Whisper models voice can use, and where they are kept.

Apart from the recognizer so that settings can name the choices without
loading numpy and CTranslate2 into every window.
"""

import contextlib
import os
import threading

import paths


# The choices offered in settings. English-only models: they are faster and
# more accurate than the multilingual ones of the same size.
#
# Whisper pads every input to 30 seconds, so the cost is a fixed floor rather
# than proportional to what was said. Measured on a Legion CPU, int8: base.en
# 0.62 to 0.72 s for 4 to 9 s of speech, word perfect; small.en 2.0 s for 4 s.
# small.en is the option for accuracy on a fast machine.
#
# Each with what its first download costs, in megabytes.
DOWNLOAD_MB = {"base.en": 140, "small.en": 480}
MODELS = tuple(DOWNLOAD_MB)
DEFAULT_MODEL = "base.en"
DEFAULT_DOWNLOAD_MB = DOWNLOAD_MB[DEFAULT_MODEL]


def models_dir():
    path = os.path.join(paths.app_data_dir(), "voice-models")
    os.makedirs(path, exist_ok=True)
    return path


def model_path(name):
    return os.path.join(models_dir(), name)


def is_downloaded(name):
    return os.path.isfile(os.path.join(model_path(name), "model.bin"))


def bytes_to_download(name):
    """An estimate, from DOWNLOAD_MB: the exact size is known only to the
    server."""
    return 0 if is_downloaded(name) else DOWNLOAD_MB[name] * 1024 * 1024


def download(name, progress=None):
    """Fetch a model into Claudio's own folder, not the shared Hugging Face
    cache, so uninstalling Claudio can remove it. Loading never reaches the
    network: it always passes local_files_only.

    `progress(received)` is called every half second with the bytes in the
    model's folder. faster_whisper reports no progress of its own, and the
    Hugging Face client writes its partial files inside that folder, so its
    size is the bytes received."""
    from faster_whisper.utils import download_model

    if progress is None:
        return download_model(name, output_dir=model_path(name))
    done = threading.Event()

    def watch():
        while not done.wait(0.5):
            progress(_folder_bytes(model_path(name)))

    threading.Thread(target=watch, name="voice-model-progress",
                     daemon=True).start()
    try:
        return download_model(name, output_dir=model_path(name))
    finally:
        done.set()


def _folder_bytes(path):
    total = 0
    for root, _dirs, files in os.walk(path):
        for file in files:
            # A partial file can be renamed while it is being counted.
            with contextlib.suppress(OSError):
                total += os.path.getsize(os.path.join(root, file))
    return total
