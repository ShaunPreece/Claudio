"""The system's own things by the names its users know them by, for the
sentences the app shows and speaks."""

import sys


_MAC = sys.platform == "darwin"

OS_NAME = "macOS" if _MAC else "Windows"
# The computer, as a person says it: "this Mac", "this PC".
COMPUTER = "Mac" if _MAC else "PC"
# Where the background Claudio's icon waits.
TRAY = "the menu bar" if _MAC else "the notification area"
# The user's own folder, as the system calls it.
HOME_FOLDER = "home folder" if _MAC else "user folder"
# Where the system lists its installed apps.
APP_LIST = "the Applications folder" if _MAC else "the Start menu"
# Keys as Claude names them to Self Drive's send_key: an everyday chord, and
# the key that reaches the menu bar.
SAVE_CHORD = "cmd+s" if _MAC else "ctrl+s"
MENU_BAR_KEY = "'ctrl+f2' to reach the menu bar" if _MAC else \
    "'alt' to reach the menu bar"
# What starts the background Claudio at the start of a session.
SIGN_IN = "log in to your Mac" if _MAC else "sign in to Windows"
# The system's own text-to-speech voices.
SYSTEM_VOICE = "system voice" if _MAC else "Windows voice"
SYSTEM_VOICES = "System voices" if _MAC else "Windows voices"
# The key that sends a message and presses a default button, as its
# keyboard labels it.
RETURN_KEY = "Return" if _MAC else "Enter"
# The key the app's shortcuts are held with, as said: wx's Ctrl is Command
# on a Mac.
SHORTCUT_KEY = "Command" if _MAC else "Control"
# The keys that move between open windows, as said.
SWITCH_KEYS = "Command Tab" if _MAC else "Alt Tab"
# The screen readers a sentence names, the system's own first.
SCREEN_READERS = ("VoiceOver and other screen readers" if _MAC
                  else "NVDA, JAWS, Narrator and other screen readers")
# The screen readers the Voice Assistant can answer through
# (`features.ASSISTANT_THROUGH_READER`). None on a Mac, where the choice is
# never offered.
ASSISTANT_READERS = "" if _MAC else "NVDA or JAWS"
# The menu item that closes the app. wx moves ID_EXIT to the application
# menu on a Mac, where it is Quit.
EXIT_ITEM = "&Quit\tCtrl+Q" if _MAC else "E&xit\tAlt+F4"


def open_menu(name, letter):
    """How to open the menu `name`, whose Windows access key is `letter`. A
    Mac menu has no access key: VoiceOver reaches the menu bar itself."""
    if _MAC:
        return f"open the {name} menu in the menu bar"
    return f"press Alt {letter} to open the {name} menu"
