"""Everything the update feature says, in one place and with no wx types, so the
wording is reviewed together and unit-tested rather than scattered across the
notice, the dialog and the settings page.

The tone rule this file follows: a screen reader is always talking, so lots of
short sentences melt into one. A long sentence carrying the thing that matters
stands out.
"""

from system_names import COMPUTER, OS_NAME

from . import downloader


# The two ways to ask. THE KEY IS WHAT THE SPOKEN SENTENCES NAME, because it
# is one press from wherever the user is; the menu item is named only by the
# settings page, which is the one place discoverability matters more than
# speed.
#
# F12 is deliberately the SAME KEY ACROSS THESE APPS, Hydra included, so it is
# learnt once rather than per app.
KEY = "F12"
WHERE = "Check for Claudio updates on the Help menu"

# The dialog the first launch after an update opens, under its version line.
UPDATED_TITLE = "Claudio updated"
SUPPORT_TEXT = ("I build Claudio in my own time, and every update takes many "
                "hours of building and testing with screen readers. If you're "
                "able to support that work, it would mean a great deal. If "
                "not, enjoy the update all the same.\n\nShaun.")


def updated(version):
    """The whole text of that dialog. Shown by the NEW process: the one that
    started the installer is gone by the time it finishes, so only the other
    side of the restart can say whether it worked."""
    return f"Claudio is now version {version}.\n\n{SUPPORT_TEXT}"


def confirm_title(version):
    """The dialog's title, which is also its accessible name. A question,
    because it is a decision."""
    return f"Install Claudio {version}?"


def confirm_heading(version):
    """The line above the notes. It says what has happened rather than
    repeating the title, so a reader looking round the dialog hears two useful
    lines instead of one of them twice."""
    return f"A newer Claudio, version {version}, is available."


def confirm_body(running, index, today, resumes=False):
    """The dialog's body: what you are on, what is on offer, how old it is,
    then what changed.

    THE RELEASE NOTES BEING READ BEFORE THE DECISION IS THE POINT OF THE
    FEATURE, which is why they are the body of a real dialog rather than a
    link. The two version numbers come first because somebody who already
    knows what is in the release wants to press the button, not listen to
    it.

    `resumes`: the window reopens in its conversation, so the user is told
    they need do nothing to get back to it."""
    if resumes:
        conversation = ("A reply in progress stops, but this conversation is "
                        "preserved and will continue automatically when the "
                        "update finishes.")
    else:
        conversation = ("A reply in progress stops, but the conversation is "
                        "kept: Continue last conversation on the Sessions "
                        "menu picks it up.")
    return (
        f"You are running Claudio {running}. Claudio {index.version} was "
        f"released {age(index.released, today)}."
        f"\n\nWhat changed:\n\n{index.notes}"
        "\n\nInstalling closes every Claudio window, runs the installer, and "
        f"opens this window again. {conversation}"
    )


def age(released, today):
    """How long ago a release was, in words somebody can picture. Exact dates
    make a reader do arithmetic; "three weeks ago" is the thing they actually
    wanted to know.

    A date in the FUTURE reads as today rather than as "in 3 days": an index
    written in another time zone can legitimately be a few hours ahead, and a
    release cannot be forthcoming."""
    days = (today - released).days
    if days <= 0:
        return "today"
    if days == 1:
        return "yesterday"
    if days < 7:
        return f"{_cardinal(days)} days ago"
    if days < 14:
        return "last week"
    if days < 60:
        return f"{_cardinal(days // 7)} weeks ago"
    return f"{_cardinal(days // 30)} months ago"


# Said the moment a check the user asked for starts, before the request.
#
# NOT JUST POLITENESS. Choosing the menu item or pressing the key leaves a
# queue of focus announcements behind it, so an answer spoken after all of
# them reaches somebody who has already moved on. This is the line the user is
# parked on while the answer is fetched.
CHECKING = "Checking for a newer version of Claudio."

# Said while the installer downloads. Progress rather than an outcome: a wait
# nobody acknowledges is indistinguishable from a dead app.
DOWNLOADING = "Downloading the update. This can take a minute."

# The download finished and matched its checksum, so Claudio is about to
# close.
#
# IT SAYS CLAUDIO WILL CLOSE BEFORE IT CLOSES. The window disappearing with no
# warning is the moment a screen-reader user loses track of where they are,
# and the installer runs with no window of its own to announce.
INSTALLING = ("The update is ready. Claudio will now close, install it, and "
              "open again by itself.")

# The user pressed Cancel. Nothing is kept, and the offer still stands: the
# next check finds the same version and asks again.
CANCELLED_DOWNLOAD = ("The update was cancelled. Claudio has not changed, and "
                      f"{KEY} offers it again whenever you want it.")

# Why a download did not finish, by downloader outcome. Pressing Install is a
# request, so the answer says what went wrong and, where there is one, what
# the user can do about it.
_DOWNLOAD_FAILURES = {
    downloader.UNREACHABLE: ("Claudio could not reach the update server. "
                             f"Check that this {COMPUTER} is connected to the "
                             "internet."),
    # The server answered, so the connection is not the problem, and saying
    # so stops the user troubleshooting their own network.
    downloader.SERVER_ERROR: ("The update server is having a problem, so it "
                              "could not send the update. Your internet "
                              "connection is working."),
    downloader.NO_ANSWER: "The update server stopped answering.",
    downloader.CONNECTION_LOST: ("The connection to the update server was "
                                 "lost part way through the download."),
}


def download_failed(outcome, folder):
    """The sentence for a download that did not finish. `folder` is where
    the installer was being saved, named when it is the problem."""
    if outcome == downloader.NO_SPACE:
        reason = f"There is not enough free space to save the update in {folder}."
    elif outcome == downloader.CANNOT_SAVE:
        reason = f"Claudio could not save the update in {folder}."
    else:
        reason = _DOWNLOAD_FAILURES.get(outcome,
                                        "Could not download the update.")
    return f"{reason} Nothing has changed. Press {KEY} to try again."

# The downloaded file did not match the checksum in the index.
#
# A SEPARATE SENTENCE FROM A FAILED DOWNLOAD, and it must stay separate. A
# truncated download is ordinary; a complete file that hashes wrong is the one
# case this whole signing scheme exists to catch, and telling the user it was
# merely a network problem would hide it.
WRONG_CHECKSUM = ("The downloaded update did not match what Claudio expected, "
                  "so it has not been run. This can mean the download was "
                  f"damaged. Nothing has changed. Press {KEY} to try again.")

# Said only for a check the USER asked for. An automatic check that fails says
# nothing, but a menu item that answers with silence reads as the app ignoring
# it.
COULD_NOT_CHECK = ("Could not check for a Claudio update just now. Your "
                   "connection or the update server may be unavailable.")

NOT_PUBLISHED = (f"Claudio updates are not published for {OS_NAME} yet, so "
                 "there is nothing to check. Updates for this copy come from "
                 "wherever you got it.")

# Said when a check or a download is already running, so a second press does
# not start another.
ALREADY_CHECKING = "Claudio is already checking for an update."


# ---- the lines the progress view speaks ------------------------------------
#
# ONE LINE PER STAGE, NEVER PER CENT. The progress bar carries the numbers;
# words carry the change of state, and a sentence repeated every per cent
# would bury them. Stages are raised as notifications, so they name no
# button: the dialog's one button is a plain Cancel, and later Close.

# Said while the bar stops moving for the installer's hash. NOT OPTIONAL:
# the one wait that shows no movement must not look like the one that has
# hung.
CHECKING_STAGE = "Checking the download."

# The last thing Claudio says before it closes, said once every control has
# been taken away (`AppUpdateDialog.nothing_left_to_do`). Anything under a
# sentence that says the app is about to close itself reads as the step that
# does it.
#
# IT SAYS HOW LONG, AND NOT TO OPEN CLAUDIO. Between the window closing and
# the new one opening, focus sits on the desktop with nothing said for tens
# of seconds (16 on a fast PC), which looks like a crash and invites opening
# Claudio again while Setup is still running.
READY_STAGE = (f"{INSTALLING} This can take up to a minute, and there is no "
               "need to open Claudio yourself.")


def up_to_date(running):
    """Said for a user-asked check that found nothing."""
    return f"You are running Claudio {running}, which is the latest version."


def skipped(version):
    """Confirms a skip, and says how to get it back, because a choice with no
    visible way out is one people are right to be wary of making."""
    return f"Claudio will not mention {version} again. {KEY} still offers it."


def update_did_not_take(running, installer_path):
    """Said instead when the restart came back on the version it started on:
    the installer ran and nothing changed.

    NAMES THE FILE, because the installer is still on disk and running it by
    hand is the way out. Silence here would leave somebody believing they had
    updated when they had not."""
    return (f"The update did not install, and Claudio is still on {running}. "
            f"The installer was downloaded and is still at {installer_path}, "
            "if you want to run it yourself.")


def settings_status(at_start, last_checked, skipped, today):
    """What the settings page says about where things stand: when Claudio
    looks, when it last did, any version being skipped, and the way to look
    now. Not an announcement; it describes the checkbox beside it and is
    rewritten whenever that changes.

    `last_checked` is a date or None."""
    when = ("each time it starts" if at_start
            else "only when you ask it to")
    looked = (f" It last looked {age(last_checked, today)}."
              if last_checked else " It has not looked yet.")
    # A skipped version is named, because it is the one reason a check can
    # honestly find nothing while a newer version exists. Without this the
    # menu item would look broken.
    turned_down = (f" You chose to skip {skipped}." if skipped else "")
    return (f"Claudio looks for a new version {when}.{looked}"
            f"{turned_down} Press {KEY}, or choose {WHERE}, to look now, "
            "whatever this is set to.")


_WORDS = ["zero", "one", "two", "three", "four", "five", "six", "seven",
          "eight", "nine", "ten", "eleven", "twelve"]


def _cardinal(n):
    """Small numbers as words. A screen reader reads "3 weeks ago" correctly
    either way, but a word sits better in a spoken sentence; past twelve the
    digits are easier to take in than the words."""
    return _WORDS[n] if 0 <= n < len(_WORDS) else str(n)

