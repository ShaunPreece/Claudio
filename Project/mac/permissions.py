"""macOS's permissions (`permissions`), each from the Privacy and Security
settings: macOS asks for one the first time an app uses what it guards, and
an unannounced prompt in the middle of something else is what setup's step
replaces.

AN AD HOC SIGNED BUILD IS A NEW APP TO MACOS EACH TIME, so a test build asks
for everything again; a Developer ID signed one keeps what was given."""

import os
import subprocess
import threading

import settings
from permission_step import Step

from . import stop_reader_permission


NEEDED = True

# How long a prompt that reports its answer is waited for.
_ANSWER_WITHIN_S = 600

_PAGE = "x-apple.systempreferences:com.apple.preference.security?Privacy_"

# AVAuthorizationStatus.
_NOT_DETERMINED, _AUTHORIZED = 0, 3


def _open_page(anchor):
    subprocess.Popen(["open", _PAGE + anchor])


_SETTINGS_APP = "com.apple.systempreferences"


def settings_open():
    from AppKit import NSRunningApplication

    return bool(NSRunningApplication
                .runningApplicationsWithBundleIdentifier_(_SETTINGS_APP))


def close_settings():
    from AppKit import NSRunningApplication

    for app in NSRunningApplication.runningApplicationsWithBundleIdentifier_(
            _SETTINGS_APP):
        app.terminate()


def _point_at_switch():
    """SYSTEM SETTINGS PUTS THE KEYBOARD WHERE IT LIKES as a privacy page
    opens, on the Screen Recording page its toolbar, so VoiceOver starts far
    from the list of apps. Each switch there has the identifier
    "<app name>_Toggle" in a row of an outline; the outline is focused with
    Claudio's row selected, which VoiceOver reads as that row and its
    switch. Needs Accessibility, so it does nothing before that is given;
    the first matching switch is the page's main list, above any second
    one such as System Audio Recording Only."""
    import ApplicationServices as ax
    from AppKit import NSRunningApplication, NSWorkspace

    from .selfdrive.ax import app_element, read, walk_all

    front = NSWorkspace.sharedWorkspace().frontmostApplication()
    if front is None or front.bundleIdentifier() != _SETTINGS_APP:
        return False
    window = read(app_element(front.processIdentifier()), "AXFocusedWindow")
    if window is None:
        return False
    wanted = (NSRunningApplication.currentApplication().localizedName()
              + "_Toggle")
    switch = next((element for element in walk_all(window)
                   if read(element, "AXIdentifier") == wanted), None)
    if switch is None:
        return False
    row = switch
    while row is not None and read(row, "AXRole") != "AXRow":
        row = read(row, "AXParent")
    outline = read(row, "AXParent") if row is not None else None
    if outline is None:
        return False
    ax.AXUIElementSetAttributeValue(outline, "AXSelectedRows", [row])
    ax.AXUIElementSetAttributeValue(outline, "AXFocused", True)
    return True


# ---- the microphone --------------------------------------------------------

def _microphone_status():
    from AVFoundation import AVCaptureDevice, AVMediaTypeAudio

    return AVCaptureDevice.authorizationStatusForMediaType_(AVMediaTypeAudio)


def _ask_microphone():
    """The prompt the first time; macOS never prompts again after an answer,
    so once refused, its settings page."""
    from AVFoundation import AVCaptureDevice, AVMediaTypeAudio

    if _microphone_status() != _NOT_DETERMINED:
        _open_page("Microphone")
        return
    answered = threading.Event()
    AVCaptureDevice.requestAccessForMediaType_completionHandler_(
        AVMediaTypeAudio, lambda _granted: answered.set())
    answered.wait(_ANSWER_WITHIN_S)


def _microphone():
    status = _microphone_status()
    refused = status != _NOT_DETERMINED
    return Step(
        key="microphone",
        title="Microphone",
        why="Claudio needs the microphone to hear you when you speak to it. "
            "It listens only while you hold a conversation with it by voice, "
            "and what you say is turned into text on this Mac.",
        how=("Press Continue, then turn on Claudio in the list that opens, "
             "in System Settings, Microphone." if refused else
             "Press Continue, then Allow in the next dialog."),
        done="Claudio can use the microphone.",
        later="The microphone, which voice needs. macOS asks the first time "
              "you speak to Claudio, or turn it on from the Permissions tab "
              "of App settings.",
        granted=lambda: _microphone_status() == _AUTHORIZED,
        ask=_ask_microphone,
        in_settings=refused,
        point_at_switch=_point_at_switch)


# ---- stopping VoiceOver ----------------------------------------------------

def _ask_accessibility():
    """macOS's own dialog the first time, which also lists Claudio on the
    page; after that, the page itself, as the dialog may not come again."""
    if settings.STOP_READER_OFFERED.get():
        stop_reader_permission.open_settings()
    else:
        stop_reader_permission.ask()


def _accessibility():
    return Step(
        key="accessibility",
        title="Accessibility",
        why="When you start talking to Claudio, it silences VoiceOver so you "
            "are not talking over each other. It does this by pressing "
            "Control, VoiceOver's own stop key. macOS asks before letting any "
            "app press keys, which is what Accessibility allows. Claudio uses "
            "it only for this, and for Self Drive when you ask it to operate "
            "an app, which includes noticing when you touch the keyboard or "
            "mouse, so it can pause and let you take over.",
        how=("Press Continue, and System Settings opens at Accessibility. "
             "Turn on Claudio in the list. This window says when it sees it "
             "is on." if settings.STOP_READER_OFFERED.get() else
             "Press Continue, then Open System Settings in the next dialog, "
             "and turn on Claudio in the list. This window says when it sees "
             "it is on."),
        done="Claudio can stop VoiceOver when you start talking.",
        later="Accessibility, so Claudio can stop VoiceOver when you start "
              "talking. Turn it on from the Permissions tab of App settings.",
        granted=stop_reader_permission.granted,
        ask=_ask_accessibility,
        in_settings=True,
        on_main=True,
        offered=lambda: settings.STOP_READER_OFFERED.save(True),
        point_at_switch=_point_at_switch,
        open_settings=stop_reader_permission.open_settings)


# ---- hearing when VoiceOver finishes ---------------------------------------

def _ask_reader_audio():
    """The tap the first time, which is what asks; once agreed, macOS's page,
    as it does not ask twice and its answer cannot be read."""
    import reader_audio_permission

    if settings.READER_AUDIO_ALLOWED.get():
        reader_audio_permission.open_settings()
    else:
        reader_audio_permission.allow()


def _reader_audio():
    return Step(
        key="reader_audio",
        title="System Audio Recording",
        why="Claudio can tell when VoiceOver has finished speaking, so the "
            "parts of a long reply follow each other without a pause, and "
            "Self Drive moves on as soon as VoiceOver is done. For that, "
            "macOS needs to let Claudio use System Audio Recording. Claudio "
            "listens only to VoiceOver, only to tell when it is quiet, and "
            "records nothing.",
        how=("Press Continue, and System Settings opens at Screen and System "
             "Audio Recording. Turn on Claudio under System Audio Recording."
             if settings.READER_AUDIO_ALLOWED.get() else
             "Press Continue, then Allow in the next dialog."),
        done="Claudio can hear when VoiceOver finishes.",
        later="System Audio Recording, so replies are read without pauses. "
              "Turn it on from the Permissions tab of App settings.",
        granted=lambda: None,
        ask=_ask_reader_audio,
        agreed=settings.READER_AUDIO_ALLOWED.get,
        offered=lambda: settings.READER_AUDIO_OFFERED.save(True))


# ---- the Voice Assistant's folder ------------------------------------------

def _ask_documents():
    """Reading the Assistant's folder is what asks: macOS holds the first
    read of Documents until its prompt is answered. Making the folder, or
    checking it is there, does not ask, so a folder left from before would
    let the prompt wait for the Assistant's first start instead."""
    import background

    try:
        folder = background.assistant_folder()
        os.listdir(folder)
        with open(os.path.join(folder, "CLAUDE.md"), encoding="utf-8") as fh:
            fh.read(1)
    except OSError:
        # Refused: the Assistant says so when it starts.
        pass


def _documents():
    from voice import keys

    return Step(
        key="documents",
        title="Documents folder",
        why="The Voice Assistant lets you ask Claude something out loud from "
            f"any app: {keys.saved().press()}, then start with Hey Claudio. "
            "It keeps its instructions in a folder called Claudio Assistant, "
            "in your Documents folder, so you can find them and change how "
            "it answers. macOS asks before an app can use Documents.",
        how="Press Continue, then Allow in the next dialog.",
        done="The Voice Assistant can use its folder in Documents.",
        later="The Documents folder, for the Voice Assistant. macOS asks the "
              "first time the Assistant starts.",
        granted=lambda: None,
        ask=_ask_documents)


# ---- Self Drive's pictures -------------------------------------------------

def _screen_capture():
    import Quartz

    return Step(
        key="screen_recording",
        title="Screen Recording",
        why="Self Drive operates apps for you. Most apps tell it what is on "
            "screen through Accessibility, but some draw their own controls, "
            "and then the only way to find them is a picture of the window. "
            "Self Drive also takes a picture when you ask what is on screen, "
            "such as a picture or a layout. For that, macOS needs to let "
            "Claudio use Screen Recording. A picture is taken only during a "
            "drive or when you ask, never in the background.",
        how="Press Continue, then Open System Settings in the next dialog, "
            "and turn on Claudio in the list. macOS then offers to quit and "
            "reopen Claudio: choose Later. Claudio reopens itself when setup "
            "is done.",
        done="Self Drive can look at windows once Claudio is next opened.",
        reopened="Self Drive can look at windows.",
        later="Screen Recording, so Self Drive can look at windows. macOS "
              "asks the first time Self Drive needs a picture.",
        granted=_screen_capture_granted,
        ask=Quartz.CGRequestScreenCaptureAccess,
        restart=True,
        on_main=True,
        in_settings=True,
        point_at_switch=_point_at_switch,
        quit_offered=_quit_offered,
        open_settings=lambda: _open_page("ScreenCapture"))


def _quit_offered():
    """Whether System Settings is offering to quit Claudio, as it does once
    Screen Recording is turned on: a sheet on one of its windows, or a
    dialog of its own. Needs Accessibility; without it, reads as not."""
    from AppKit import NSRunningApplication

    from .selfdrive.ax import app_element, read

    running = NSRunningApplication.runningApplicationsWithBundleIdentifier_(
        _SETTINGS_APP)
    if not running:
        return False
    app = app_element(running[0].processIdentifier())
    for window in read(app, "AXWindows") or ():
        if read(window, "AXSubrole") in ("AXDialog", "AXSystemDialog"):
            return True
        if any(read(child, "AXRole") == "AXSheet"
               for child in read(window, "AXChildren") or ()):
            return True
    return False


def _screen_capture_granted():
    """A RUNNING PROCESS NEVER SEES SCREEN RECORDING SWITCHED ON: its own
    CGPreflightScreenCaptureAccess stays false until it is reopened. A new
    process sees it at once, and one Claudio starts counts as Claudio, so a
    system helper asks. Blocks for about 50 ms; never on the UI thread."""
    import Quartz

    if Quartz.CGPreflightScreenCaptureAccess():
        return True
    try:
        answer = subprocess.run(
            ["osascript", "-l", "JavaScript", "-e",
             "ObjC.bindFunction('CGPreflightScreenCaptureAccess', "
             "['bool', []]); $.CGPreflightScreenCaptureAccess()"],
            capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return answer.stdout.strip() == "true"


def steps(voice, assistant, self_drive):
    """The ones macOS asks with a prompt of its own first, then the ones
    turned on in System Settings, together. Accessibility comes before
    Screen Recording: with it, Claudio puts the keyboard on its own switch
    there (`_point_at_switch`), and Screen Recording is last as macOS may
    quit Claudio to apply it."""
    wanted = []
    if voice or assistant:
        wanted.append(_microphone())
    wanted.append(_reader_audio())
    if assistant:
        wanted.append(_documents())
    if voice or assistant or self_drive:
        wanted.append(_accessibility())
    if self_drive:
        wanted.append(_screen_capture())
    return [step for step in wanted
            if step.granted() is not True and not step.agreed()]


def every_step():
    """Every permission, given or not, in the order setup asks."""
    return [_microphone(), _reader_audio(), _documents(), _accessibility(),
            _screen_capture()]
