"""Which of Claudio's features this system has. A feature a system lacks is
left out of the conversation, App settings and the user guide rather than
offered and then refused."""

import sys


# Each system's half is in `win/selfdrive` and `mac/selfdrive`.
SELF_DRIVE = sys.platform in ("win32", "darwin")

# VoiceOver reads back the text deleted from the box it is on, so on a Mac a
# sent message is heard again unless a fresh box replaces the sent one, which
# VoiceOver announces instead (`mac/chat_control.empty_sent`). Which is less
# in the way is the user's choice. Windows' screen readers say nothing when
# the box empties, so there is nothing to choose.
SPEAK_SENT = sys.platform == "darwin"

# App settings' explanations as read-only text boxes, which Tab reaches and
# a screen reader reads a line at a time: Windows' readers can pass over
# static text between controls. VoiceOver reads static text in order, so on
# a Mac a box would only add a Tab stop.
ABOUT_BOXES = sys.platform == "win32"

# Command and the key left of Z moves between Claudio's windows
# (`ui.window_cycle`). macOS's own shortcut for it finds one window per
# Claudio process; Windows lists every Claudio window in Alt+Tab.
WINDOW_CYCLING = sys.platform == "darwin"

# The Voice Assistant answering through the user's screen reader
# (`voice.screen_reader.ReaderChannel`). NVDA and JAWS take a line from a
# process that is not in front; VoiceOver does not (`channels.READER_TAKES_LINES`),
# and the assistant is never in front.
ASSISTANT_THROUGH_READER = sys.platform == "win32"
