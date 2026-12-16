"""Windows' screen reader audio (`screen_reader_audio`): the reader's own
audio sessions' peak meters, as Self Drive reads them."""

from .selfdrive import reader_audio


has_been_spoken = reader_audio.has_been_spoken


def listener():
    return reader_audio.Listener(
        opener=lambda: reader_audio.open_meter(reader_only=True))
