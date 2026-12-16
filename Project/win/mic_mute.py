"""Windows' headset mute (`mic_mute`): not reported to apps, so the spoken
"mute" is the only one."""


class _Nothing:
    def stop(self):
        pass


def follow(on_change):
    return _Nothing()
