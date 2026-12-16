"""Self Drive's part of the user guide.

One copy, read by two audiences: the User Guide window shows it as a section,
and the `help` tool hands it to Claude to answer a question about Self Drive
in the user's own words. Markdown, as the rest of the guide is.

Plain hyphens only: screen readers skip em and en dashes or announce them
awkwardly.
"""

import sys


# Each system's words, so the User Guide can carry both: the key that ends a
# line, the modifiers that do nothing alone, the chord that switches apps,
# where the system lets an app watch the keyboard, what else Escape does in
# the user's turn, the browser in the forms example, and what pictures of a
# window need.
WORDS = {
    "Windows": ("Enter", "Shift, Control, Alt or Windows", "Alt+Tab", "",
                " It does not reach the app.", "Edge", ""),
    "Mac": ("Return", "Shift, Control, Option or Command", "Command+Tab",
            " On a Mac, that means allowing Claudio under Accessibility, "
            "in Privacy and Security settings.",
            " The app gets the Escape as well.", "Safari",
            "\n\nPictures of a window need Claudio allowed under Screen "
            "Recording, in Privacy and Security settings; setup offers it "
            "when Self Drive is on. Without it, Claude can still operate "
            "most apps, through what they tell your screen reader, but not "
            "one that draws its own controls, and it cannot describe your "
            "screen."),
}
SYSTEM = "Mac" if sys.platform == "darwin" else "Windows"


def text(system=SYSTEM):
    """The section as `system` has it."""
    (return_key, lone_modifiers, switch_apps, allow_watching,
     turn_escape, browser, pictures) = WORDS[system]
    return f"""\
## Self Drive: letting Claude operate an app

Self Drive lets Claude operate another app or website for you, using the
keyboard and mouse, and saying every step out loud as it goes. It is meant for
apps that are hard or impossible to use with a screen reader, and for checking
or testing something without doing every step yourself.

To start a drive, ask in the conversation. For example: "open the Rode app and
turn the headphone volume down", or "self drive the website and check the
sign-up form works". Claude starts the drive itself, and when it is finished it
speaks a short summary, hands the keyboard back to you, and puts you back in
the window you asked from. When the job ends with something only you should
do, it can leave you there instead, in the right field, and the summary says
what to do. To find out more about Self Drive at any time, ask
Claude, for example "what is Self Drive?" or "how do I stop a drive?".

Some requests need no drive. Asking Claude to open an app or a web page opens
it and hands it straight to you, and asking it to describe what is on your
screen takes a picture of the window in front and describes it in the reply.
Neither takes your keyboard or speaks in Self Drive's voice, and both work even
with Self Drive turned off.

While a drive is running, the app being driven is in front of you, so
everything is spoken in Self Drive's own voice rather than shown in Claudio.
Each drive starts by reading back the task and the mode, so you know the right
job is running. A camera shutter sound plays whenever Claude takes a picture of
the screen to look at it. When Claude presses the same key several times, such
as arrowing down a list to an item, it says so once and stops as soon as it
reaches the item.

If another window comes in front of the app being driven, Self Drive stops
rather than typing into it, and says which window is in front. A notification
is the exception: Self Drive brings the app back in front, says "A notification
took the front", and carries on, without cutting off your screen reader reading
the notification. If you pressed a key yourself, the drive has already paused,
and it is never brought back for you.

How much it asks you:

- Ask me before every action: each step waits for you to continue or skip it.
  The slowest, and the most control.
- Speak each step, ask only before anything permanent: steps are announced and
  carried out, but anything that spends, sends, deletes or overwrites waits for
  you first.
- Unattended, never ask: nothing waits for you, not even something that cannot
  be undone. Only for jobs you are happy to leave running.

Say how you want it to run if it matters ("ask me before each step", "run it
unattended"). If you do not say, it uses the choice in App settings, on the
Self Drive tab, "When you do not say how, a drive runs as".

When a step waits for you, a window called Self Drive comes to the front and
your screen reader reads what Claude is about to do. Its buttons are Continue,
Skip, Take over and Stop drive. {return_key} presses the button you are on,
which is Continue when the window opens, and Escape skips. Take
over opens a box asking what Claude should do instead: type your instruction
and press {return_key}, and Claude carries on with it, or leave it empty to
carry on with no instruction. Stop drive ends the drive completely. Once you
have answered, the app being driven is put back in front before anything is
done in it.

You can leave the Self Drive window to look at the app first, and {switch_apps}
back to answer. When you continue, Self Drive checks the step still makes
sense. If focus has moved, it is put back where the step needs it, and if the
page has scrolled, a click follows what it was aimed at. If something has
really changed, such as the text in the field, or you pressed Enter, Space or
clicked in the app yourself, the step is not done: Self Drive says something
changed, and Claude looks at the app again before deciding what to do.

To hear the plan before anything is touched, ask for a rehearsal ("rehearse it
first", "do a dry run"). The drive starts with "Rehearsal" rather than the
mode, and Claude announces every action it would take, but nothing is clicked,
typed or opened. Because nothing is pressed, the app stays on the screen it
started on, so a rehearsal shows how Claude reads the task and plans its first
steps rather than the whole job. If the app is not open, Claude opens it
before the rehearsal starts. Ask for the real drive afterwards.

For a drive with no speech, such as when you are recording a demo of an app,
ask for a silent drive ("do it as a silent drive"). Self Drive then says
nothing and plays no sounds, and never interrupts your screen reader, so only
the app and your screen reader are heard. Each step waits until your screen
reader has gone quiet, so nothing it says about the last step is cut off. It always runs unattended. It still speaks if something goes wrong or
if Claude cannot finish the task, and a key pressed by accident pauses it, as
in any drive. If the demo has you press keys in the app yourself, such as a key
Self Drive cannot press, say so ("I will be pressing keys myself"), and your
keys go through without pausing it. A click with a mouse, touchpad or
touchscreen still pauses it, but your screen reader's own click key does not.
To stop such a drive, {switch_apps} to Claudio and press Stop.

Pressing any key while a drive is running pauses it, in every mode, and so
does a click, except during your turn in a field (see Filling in forms with
Self Drive). {lone_modifiers} pressed on their own do not, and
nor does your screen reader's click key. This is deliberate: if you start using
the computer, Self Drive stops rather than typing into whatever you are doing.
The key you pressed still reaches the app in front. A window called Self Drive
paused opens, saying what Claude last did, with Continue, Take over and Stop
drive buttons. It stays open until you choose, so {switch_apps} away and back
as you need. Escape continues. When you continue, Claude looks at the app
again before doing anything, so the step it was about to take may not be the
one it takes.

You can answer a drive by voice. The voice key sends what you say to the
project that is driving, whatever is in front; the listen lock does while it
is talking to that project. When a step waits for you, say
continue, skip or stop, or "No" on its own to skip. While the drive is paused,
say continue or stop. While it is running, say wait to pause it, or stop to
end it. To tell Claude what to do instead, start with "take over" or "no", as
in "take over, open the Documents folder" or "no, use the other file": the
step is not done, and Claude goes on from what you said. Say "take over" on
its own to open the box, then say your instruction. Anything else is not acted
on, and Self Drive reminds you what to say, so talk in the room does not steer
the drive. While you are talking, Self Drive stops speaking and the next step
waits until it has heard you.

Self Drive has to be able to see your keyboard and mouse to notice you, so a
drive does not start if the system will not let it.{allow_watching}{pictures}

To turn Self Drive off altogether, untick "Let Claude drive apps when you ask it
to" in App settings, on the Self Drive tab. Its voice and speed are on the same
tab.

## Filling in forms with Self Drive

Self Drive can fill in a form for you, such as a booking, an application or
a sign-up page, including one whose fields your screen reader cannot name.
Give Claude the details, typed in your message or in a document or photo you
insert, and ask. For example: "fill in the travel form in {browser} with the
details from this passport photo, and ask me before submitting". Claude puts
each detail in its field and says each one as it goes, so you hear that it
is right. Asking it to check with you before submitting keeps the last word
yours. Details you give Claude are sent to it, like anything else in the
conversation.

Some fields are yours to fill in, such as a password, a security code or a
card number, and Claude never asks for them in the conversation. When the
drive reaches one, Self Drive says "Your turn", names the field with
anything the screen shows about what goes in it, such as a date's format,
and puts you in it. That helps most where the field has no label of its own
for your screen reader to read. Type as you would anywhere: your keys and clicks do not pause the
drive. When you have finished, move out of the field with Tab or a click,
and the drive carries on. {return_key} ends your turn too, but in many forms
it also sends the form, so Tab is the safe way out. There is no time limit, and you can
switch to another app on the way, to fetch a password for example; only
moving to another control in the app being driven ends your turn. Claude is
told what the field holds, except a password field, which is never read. If
what you typed does not fit what the field asks for, or the page says it is
wrong, Claude says what is wrong and hands you the same field again.
To pause the drive during your turn instead, press Escape.{turn_escape}
Continue then puts you back in the field to carry on your turn."""


GUIDE = text()
