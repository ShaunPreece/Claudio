"""The Voice Assistant's voice as two choices, what speaks and then which of
its voices, over the one setting that stores both (`settings.ASSISTANT_VOICE`,
see `voice.kokoro`). No wx: App settings shows it."""

from system_names import ASSISTANT_READERS, OS_NAME
from voice import kokoro


NATURAL = "natural"
SYSTEM = "system"
READER = "reader"


class AssistantVoices:
    def __init__(self, saved, system_voices, through_reader):
        """`saved`: the setting, None for never chosen. `system_voices`: the
        installed voices' names. `through_reader`: whether a screen reader
        here can speak the answers."""
        # (kind, its label, [(setting, label)]), in the order the question
        # asked at setup gives them (`feature_switches.voice_choices`).
        self._kinds = [
            (NATURAL, "Natural voice",
             [(kokoro.setting_for(voice), label)
              for voice, label in kokoro.VOICES]),
            (SYSTEM, f"{OS_NAME} voice",
             [(kokoro.WINDOWS_DEFAULT, f"{OS_NAME} default")]
             + [(name, name) for name in system_voices]),
        ]
        if through_reader:
            self._kinds.append(
                (READER, f"Your screen reader, {ASSISTANT_READERS}",
                 [(kokoro.SCREEN_READER, "The voice your screen reader uses")]))
        # The voice picked for each kind, so that going to another kind and
        # back does not lose it.
        self._picked = [0] * len(self._kinds)
        self._picked[0] = self._place(
            0, kokoro.setting_for(kokoro.DEFAULT_VOICE))
        self._kind = 0
        self._start_at(saved)

    def _start_at(self, saved):
        natural = kokoro.voice_from_setting(saved)
        wanted = saved if natural is None else kokoro.setting_for(natural)
        for index in range(len(self._kinds)):
            place = self._place(index, wanted)
            if place is not None:
                self._kind, self._picked[index] = index, place
                return
        # Uninstalled since it was chosen, or the system's speech could not
        # list it: kept, so that saving does not silently change it.
        self._kind = 1
        voices = self._kinds[1][2]
        voices.append((wanted, wanted))
        self._picked[1] = len(voices) - 1

    def _place(self, index, setting):
        settings = [value for value, _label in self._kinds[index][2]]
        return settings.index(setting) if setting in settings else None

    @property
    def kind_labels(self):
        return [label for _kind, label, _voices in self._kinds]

    @property
    def kind_index(self):
        return self._kind

    @property
    def voice_labels(self):
        """The voices of the kind chosen."""
        return [label for _setting, label in self._kinds[self._kind][2]]

    @property
    def voice_index(self):
        return self._picked[self._kind]

    def choose_kind(self, index):
        self._kind = index

    def choose_voice(self, index):
        self._picked[self._kind] = index

    @property
    def setting(self):
        """What to save."""
        return self._kinds[self._kind][2][self.voice_index][0]

    @property
    def is_reader(self):
        return self._kinds[self._kind][0] == READER
