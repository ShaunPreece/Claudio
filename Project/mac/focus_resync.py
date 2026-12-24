"""macOS's half of `focus_resync`: nothing to do. The late foreground event
it repairs comes from Windows' app switcher, and VoiceOver has not been seen
losing focus on a return to the app with Command+Tab."""


def watch_stray_foreground(on_stray):
    pass


def tell_focus(window):
    pass
