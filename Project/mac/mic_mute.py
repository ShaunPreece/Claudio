"""macOS's headset mute (`mic_mute`): AVAudioApplication's input mute
handler (macOS 14 and later), which the system calls when the user mutes with
the headset, such as pressing an AirPods stem, while the app records."""

from applog import log

from . import main_thread


class _Following:
    def __init__(self, on_change):
        self._on_change = on_change
        self._on = False

    def start(self):
        try:
            from AVFoundation import AVAudioApplication
        except ImportError:
            return self

        def changed(muted):
            try:
                self._on_change(bool(muted))
            except Exception as exc:
                log(f"headset mute handler failed: {exc!r}", name="voice")
            return True

        # Held: the block is called long after this returns.
        self._changed = changed
        try:
            ok, error = main_thread.on_main(
                lambda: AVAudioApplication.sharedInstance()
                .setInputMuteStateChangeHandler_error_(changed, None))
        except Exception as exc:
            log(f"headset mute not followed: {exc!r}", name="voice")
            return self
        self._on = bool(ok)
        if not ok:
            log(f"headset mute not followed: {error}", name="voice")
        return self

    def stop(self):
        if not self._on:
            return
        self._on = False
        try:
            from AVFoundation import AVAudioApplication

            main_thread.on_main(
                lambda: AVAudioApplication.sharedInstance()
                .setInputMuteStateChangeHandler_error_(None, None))
        except Exception as exc:
            log(f"headset mute still followed: {exc!r}", name="voice")


def follow(on_change):
    return _Following(on_change).start()
