"""The in-app User Guide (Help menu). A read-only, fully navigable explanation of
first-run setup and every menu, with extra detail on the things that behave
differently here than in the Claude Code terminal (Remote Control, login,
account usage, the model and permission pickers).

Written in markdown and shown formatted (`DocumentDialog`): each section is a
heading, which H moves between. Plain hyphens only: screen readers skip em and
en dashes or announce them awkwardly.

One text serves both systems. A line opening `[Windows] ` or `[Mac] ` is
shown only on that system, without its mark; on a Mac, keys and the computer
are then named as the Mac has them (`for_system`).
"""

import re
import sys

import settings
from selfdrive import guide as selfdrive_guide
from ui import spoken_steps, voice_listener
from ui.markdown_dialog import DocumentDialog
from ui.voice_turns import VoiceTurns
from voice import kokoro
from voice import models as voice_models


SYSTEM = "Mac" if sys.platform == "darwin" else "Windows"

_MARK = re.compile(r"^(\s*)\[(Windows|Mac)\] ?")

# On a Mac, wx binds Ctrl in a shortcut to Command.
_MAC_WORDS = ((re.compile(r"\bCtrl\+"), "Command+"),
              (re.compile(r"\bEnter\b"), "Return"),
              (re.compile(r"\bPCs\b"), "computers"),
              (re.compile(r"\bPC\b"), "Mac"))


def for_system(text, system=SYSTEM):
    """`text` as `system` shows it: the other system's lines gone, the marks
    taken off, and on a Mac its own names for keys and the computer."""
    lines = []
    for line in text.split("\n"):
        mark = _MARK.match(line)
        if mark:
            if mark.group(2) != system:
                continue
            line = mark.group(1) + line[mark.end():]
        lines.append(line)
    text = "\n".join(lines)
    if system == "Mac":
        for pattern, word in _MAC_WORDS:
            text = pattern.sub(word, text)
    return text


def _only(system, block):
    """Every line of `block` marked for `system` alone."""
    return "\n".join(f"[{system}] {line}" for line in block.split("\n"))


# The voice features, on both systems.
_VOICE = f"""\
- Speaking instead of typing: on unless you turn it off, and not a Tools item
  for that reason. Its switch is "Speak to your Claudio projects" on the
  Voice tab of App settings. Press the voice key while a
  Claudio window is in front and what you say is sent there as if you had
  typed it, so the reply comes through your screen reader as usual and you
  can stop, skip and repeat it. The window has to be in front when you start
  talking, not when you finish, because where you are looking can change
  while you are still speaking; with one of its dialogs in front, the
  Voice Assistant answers instead, and with it off you are told to close
  the dialog and try again.
  That window is now the project you are talking to. Press the voice key in
  another app, a web page you are testing for example, and what you say
  goes to that project, which reads its reply to you there and asks for any
  permission out loud. Before you have spoken to a project, it goes to the
  open project window you were in last. While a project is running a Self
  Drive, what you say goes to that project whatever is in front, so you can
  stop the drive from the app it is driving. Say "talk to" and the name of
  an open project, such as "talk to Hydra", to talk to another, "talk to
  the assistant" to talk to the Voice Assistant, and "which project?" to hear who you are talking to.
  Start with Hey Claudio, as in "Hey Claudio, what time is it?", and that
  one sentence goes to the Voice Assistant wherever you are, while you
  carry on talking to the same project after it. That includes commands:
  "Hey Claudio, stop" stops the assistant, and "stop" on its own stops the
  project or Self Drive you are talking to. Hey Claudio has to come
  first, so "Claudio should start faster" said to a project is sent to the
  project. Hi Claudio, OK Claudio and Hey Claude
  work too. Say Hey Claudio on its own and it answers "Yes?": what you say
  next, within {voice_listener.ANSWER_CALL_WITHIN_S} seconds, goes to it.
  [Windows] The voice key is a double tap of Control unless you choose another: a
  [Windows] double tap of Shift, or a key combination, made by ticking the keys to hold
  [Windows] (Control, Alt, Windows and Shift) and choosing the key to press with them.
  [Windows] A combination needs Control, Alt or Windows in it, and Save tells you if
  [Windows] another program already uses it.
  [Mac] The voice key is Control+Shift+Space unless you choose another
  [Mac] combination, made by ticking the keys to hold (Control, Option, Command and
  [Mac] Shift) and choosing the key to press with them. A combination needs Control
  [Mac] or Command in it, and Save tells you if another app already uses it. There
  [Mac] are no double taps on a Mac: a double tap of Control is macOS's own
  [Mac] Dictation shortcut, and watching for one needs a permission a combination
  [Mac] does not.
  Speech recognition is downloaded when voice input is switched on, during
  setup or in App settings. If it is still not on this PC, for example
  because that download was cancelled, a press of the key downloads nothing
  by itself. Claudio says that speech
  recognition needs a download of about {voice_models.DEFAULT_DOWNLOAD_MB} megabytes and asks you to press
  the key again to start it, so a key pressed by accident costs you a
  sentence and no more. Press it again within half a minute and the download
  starts; leave it longer and you are asked again rather than surprised.
  Claudio says when it is ready.
  From then on, the microphone closes by itself
  {settings.MIC_QUIET_AFTER.default} seconds after you stop talking, or
  {settings.MIC_WAIT_FOR_SPEECH.default} seconds after it opens if you say nothing; pressing the voice
  key closes it sooner. Both times can be changed on the Voice tab, where
  Never leaves closing it to the voice key. Pressing the key stops your
  screen reader, and a reply that arrives while you are talking waits until
  the microphone closes, rather than being read over you. A rising tone means Claudio is
  listening, and a falling one that it has stopped; a longer rise of three
  notes means the Voice Assistant is about to answer rather than a project,
  which is worth listening for. A low double tone means
  nothing was sent, because nothing was recognised or the last recording is
  still being worked out. Speech is recognised on this PC, and nothing is
  sent anywhere until it becomes your message. On the Voice tab you can also
  choose a more accurate but slower recognition model.

- The listen lock: keeps the microphone open so you can talk to Claude without
  pressing a key each time, for when you are away from the keyboard.
  [Windows] Hold Shift and double tap Control to turn it on; the Listen lock tab offers
  [Windows] Control held with a double tap of Shift, or a key combination, instead.
  [Mac] Press Control+Shift+L to turn it on; the Listen lock tab offers another
  [Mac] combination instead.
  It is for headphones or a headset: through speakers, Claude hears its own replies
  and can keep answering itself until you stop it. Each time, a dialog over
  the window explains it, and listening starts when you press Start
  listening; Cancel leaves it off. Untick "Show this each time the listen
  lock starts" in the dialog, or "Explain the listen lock each time it
  starts" on the Listen lock tab, to go straight to listening; Claudio then
  says "Listen lock on" and who you are talking to. Started with
  no Claudio window in front, the Voice Assistant says it instead.
  The listening tone carried a note higher plays once the microphone is open,
  and a falling run of four notes when it ends. Everything you say goes to the Claudio window that was in front
  when you turned it on, or if none was, to the project you were talking to
  with the voice key, or to the Voice Assistant. It stays there however you
  move around, so a notification taking the front cannot send your next
  sentence somewhere else. Say "talk to the assistant", or "talk to" and the
  name of an open project, such as "talk to Hydra", to change it; "which
  project?" says where you are talking, and starting with Hey Claudio asks the
  Voice Assistant one thing, as with the voice key. "Switch
  to" and "go back to" work too, but only for a project that is open: "switch
  to dark mode" is sent to Claude as a message. A
  project's replies to what you said are read wherever you are, not only
  while its window is in front:
  [Windows] by NVDA or JAWS, or a Windows voice with Narrator.
  [Mac] by VoiceOver while you are in its window, and in the Voice Assistant's voice
  [Mac] while you are somewhere else, since VoiceOver reads only the app in front.
  While you are talking to a project, it asks for permission out loud
  [Windows] in a Windows voice instead of in a dialog: say yes, no, or always, or
  [Windows] press Control, Windows, Shift and Y, N or A.
  [Mac] in the Mac's system voice instead of in a dialog: say yes, no, or always, or
  [Mac] press Control, Command, Shift and Y, N or A.
  A faint tick plays as it hears you start talking, a single one for
  a project and a double one for the Voice Assistant. Each time you stop talking for
  {settings.LOCK_QUIET_AFTER.default} seconds, a short soft tone plays and what you said is sent; the Listen
  lock tab can make that pause longer, for thinking aloud as you work. Turning
  the lock off with its key sends what you said without waiting for the
  pause; saying "stop listening" does not. Its own
  messages, such as why it stopped, come from your screen reader when you are
  talking to a Claudio window, and in the Voice Assistant's voice otherwise.
  The microphone hears everything, so say "mute", or use your headset's own
  mute, when you are talking to someone else. Sounds that are not speech, such as doors,
  beeps and footsteps, are ignored.
  Start talking while Claude is speaking and it stops at once, the screen
  reader included.
  [Mac] Stopping VoiceOver needs Claudio allowed under Accessibility in System
  [Mac] Settings, Privacy and Security; without it, VoiceOver finishes what it is
  [Mac] saying, and everything else works the same. Claudio offers to set this up
  [Mac] the first time you speak to one of its windows, and the Permissions tab
  [Mac] of App settings does it later.
  While Claude is working, what you say joins its work, as typed words
  would, so you can correct it or change its course mid-task. Say "stop" or
  "cancel" on its own to stop Claude, as its Stop button does; "never mind"
  and "enough" are sent as ordinary messages in the lock.
  To pause it without ending it, say "mute": it stays on but acts on nothing
  you say until you say "unmute", for a headset with no mute of its own.
  Anything else you say while it is muted plays a soft falling cue, to say
  it was heard and not sent.
  To hear a reply again, say "repeat" or "latest message"; "previous message"
  and "next message" move back and forward through Claude's replies, and a
  new reply starts again from the latest. These work with the voice key too,
  and nothing you say for them is sent to Claude.
  To end it, say "stop listening", press the voice key or the listen lock
  key, or say nothing for {settings.LOCK_IDLE.default} minutes, which the Listen lock tab can change. While
  it is on, this PC does not go to sleep, though the screen can still turn
  off. Many headsets make all sound, your screen reader included, lower
  quality while their microphone is open, until the lock ends: a Bluetooth
  headset switches to its telephone-quality hands-free mode, and many wired
  and USB ones play the microphone into your ears, adding a hiss. Logitech
  calls this sidetone, and its Logi Tune app can turn it down.
  Voice input and the lock use whichever microphone your computer has as
  its default. When that changes, such as when you connect a headset or put
  it away, the lock moves to the new one and says "Now listening through"
  and its name.
  While the lock is talking to a window, that window's message box turns
  red and its status bar adds "Listen lock on".

- Voice Assistant: opens a dialog that says what the Voice Assistant is,
  whether it is on now, and turns it on or off. The same switch as "Voice
  Assistant: answer out loud when you start with Hey Claudio" on the
  Voice Assistant tab of App settings. It is
  off until you turn it on,
  [Windows] and starts with Windows from then on.
  [Mac] and starts when you log in to your Mac from then on, in the menu bar.
  With it on, pressing the voice key and starting with Hey Claudio,
  anywhere, gives you an answer out loud. It also answers when no project is
  open, and after you say "talk to the assistant". It
  answers in its own voice, sentence by
  sentence as it writes, while you carry on with what you are doing, and a soft
  tick plays every {VoiceTurns.BLIP_EVERY} seconds while it works. Pressing the voice key while
  Claude is talking silences it at once; if Claude is still working, what you
  say next replaces what it was doing. Say "stop", "cancel" or "never mind"
  on its own and Claude stops altogether, with a soft falling tone and nothing
  said. That works in a Claudio window too, the same as its Stop button.
  When you switch it on the first time, Claudio asks which voice it should
  use. Nothing is chosen for you, and Back or Escape returns you to where you
  were with nothing changed. The natural voice sounds the most like a person,
  but needs a fast computer and a {kokoro.DOWNLOAD_MB} megabyte download.
  [Windows] The Windows voice works on any PC, including slower ones. Your screen reader, NVDA or JAWS, also works on any PC, but moving around in another app stops the answer. Narrator cannot speak the answers, so with Narrator the Windows voice is used instead.
  [Mac] The Mac's system voice works on any Mac, including slower ones.
  Switching it on also downloads speech recognition, about
  {voice_models.DEFAULT_DOWNLOAD_MB} megabytes, in a window that shows the
  progress and stays open until it is done. If the natural voice is chosen
  but not downloaded, because you cancelled or the download failed,
  [Windows] the Voice Assistant uses a Windows voice meanwhile,
  [Mac] the Voice Assistant uses the Mac's system voice meanwhile,
  and Download missing voice files, on the Voice Assistant tab of App
  settings, fetches whatever is still missing. Remove natural voice files,
  on the same tab, frees the space once another voice is chosen.
  Speaking into a Claudio window never needs the natural voice, which is why
  it belongs to the Voice Assistant.
  It answers in the Assistant on the Projects menu, so
  Ctrl+Shift+A opens what you have been saying and lets you read it, carry on
  by typing, or paste something in. Say "new conversation" or "clear" on its
  own to start a new conversation; your next request after a quiet spell also
  starts one, {settings.ASSISTANT_FRESH_AFTER.default} minutes unless you change it on the Voice Assistant tab, where Never
  keeps one conversation going.
  When Claude needs your approval for a tool, it asks out loud: press the
  voice key and say yes, no or always, or press
  [Windows] Control+Windows+Shift with Y, N or A.
  [Mac] Control+Command+Shift with Y, N or A.
  A question waiting takes your answer wherever you are, even with a
  Claudio window in front. Always means yes to that tool for the rest of the
  conversation; for a command, it switches the conversation to Auto mode,
  where Claude Code still stops a risky command, and the next conversation
  starts in the mode chosen on its Claude menu. Anything other than a plain
  yes is a no, and what you said is passed on to Claude. If you have not
  answered a few seconds after the question ends, it asks once more; if
  there is still no answer, the request is cancelled and Claude does not ask
  about it again unless you bring it up. It never speaks while you are
  talking. When Claude wants several things at once, they are asked about
  one at a time. Tools that only look, such as reading or searching your mail, go
  ahead without asking. On the Voice Assistant tab you can also choose what the
  assistant speaks with, then its voice (one of {len(kokoro.VOICES)} natural
  voices, or any of the system's own) and how fast it speaks, and press Play sample to hear them.
  [Windows] Through your screen reader, the voice and the speed are the ones set there.
"""


# The figures below are the constants', so the guide cannot drift from them.
# Its noqa S608 is on the closing quotes: this is markdown for the reader, not
# a query, and "select" and "from" in it are words.
GUIDE_TEXT = f"""\
# Claudio user guide

Claudio is an accessible desktop front-end for Claude Code, built for
screen-reader users. You type in the message box, press Enter, and Claude's
reply appears in the conversation.

By default each reply is spoken aloud as it arrives and focus stays in the
message box, so you can listen and carry straight on typing. If you turn
"Speak each reply aloud" off (Ctrl+Shift+S), Claudio instead plays a short cue
and moves focus to the start of the new reply so you can read it at your own
pace. Either way, Ctrl+E returns to the message box and Ctrl+R jumps to the
latest reply in the conversation.

[Mac] When you send a message, a fresh, empty message box takes its place, so
[Mac] VoiceOver says "edit text" rather than reading your message back. To hear
[Mac] your message read back instead, turn on "Speak my sent messages" on the
[Mac] General tab of App settings.

[Mac] VoiceOver reads a long reply in parts. To start each part as soon as the
[Mac] last one ends, Claudio needs to hear when VoiceOver has finished, which
[Mac] macOS allows under System Audio Recording in Privacy and Security. Claudio
[Mac] listens only to VoiceOver, only to tell when it is quiet, and records
[Mac] nothing. Without it, there is a pause of a few seconds between parts.
[Mac] Claudio offers to set this up the first time one of its windows is in front
[Mac] with VoiceOver on, and the Permissions tab of App settings does it
[Mac] later.

Everything below explains how to get started and what each menu does. There is
extra detail on the few features that work differently here than in the Claude
Code terminal. Press H to move to the next section of this guide and Shift+H
to go back, as you would by heading on a web page.
[Mac]
[Mac] Keys are named here as a Mac has them. An F key such as F1 may need the
[Mac] Fn key held as well, depending on your keyboard settings.


## Getting started

New to Claudio, or to building with Claude? The Claudio tutorial, on the Help
menu, walks through it step by step, with worked examples. This guide is the
reference for every menu and setting.

The first time you run Claudio, a Welcome to Claudio window opens instead of a
conversation. It says what setup will do; press Get started and each step
opens in a window of its own. Each step is offered once, except choosing a
project folder, which is asked for until you choose one. Every step stays
reachable later from the menus and App settings.

To leave setup part way, press Leave setup or Escape, and confirm. The next time you open
Claudio, the Welcome window opens again and carries on from the first step
not done.

1. Installing Claude Code. Claudio is a front-end for Claude Code and needs it
   installed. If it is missing, setup installs it for you using
   Anthropic's official installer, which downloads directly from Anthropic and
   needs no other software. This can take a few minutes. The Installing Claude
   Code window stays open until it is done, and says every
   {spoken_steps.STILL_EVERY_SECONDS} seconds that it
   is still working. If the install fails, the cause is usually the internet
   connection: check that the PC is online and press Try again. The Status
   box holds the error. Setup goes no further until Claude Code is
   installed: Close leaves the Welcome window offering Continue setup, which
   tries again. The installed
   Claude Code then keeps itself up to date automatically. If you already have Claude
   [Windows] Code from another method (npm or winget), Claudio detects that and updates it
   [Mac] Code from another method (npm or Homebrew), Claudio detects that and updates it
   the matching way instead. You can also trigger this later from Claude menu,
   Check for Claude Code updates.

2. Signing in. Claudio uses the same Claude account and login as the terminal.
   Claude Code needs a paid Claude plan (Pro, Max, Team or Enterprise) or an
   Anthropic Console account; a free Claude account cannot sign in to it.
   If you are not signed in, Claudio's Sign in window explains what will
   happen. When you press Continue, your web browser opens by itself at the
   Claude sign-in page; approve access there, and Claudio
   comes back to the front and tells you which account you are signed in as. If
   the page opens behind other windows, Claudio brings it to the front. If it
   does not open at all within a few seconds, Claudio opens a sign-in page
   itself; that page shows a code, so press the focused button in the Sign in
   window, paste the code into the box that appears and press Enter. The same
   box is behind "The website showed a code". If no browser opens, "The
   browser did not open" puts the sign-in link on the clipboard to paste into
   your browser. If signing in inside
   Claudio does not work, it offers a terminal instead, which signs you in the
   same way. If you are already signed in, Claudio simply asks whether you want
   to keep using that account: press Keep this account, or Switch account to
   sign in with a different one.

3. Where to keep your projects. A project is a folder for one piece of work,
   holding the files Claude reads and writes for it, and every project goes
   inside one main folder, which Claudio lists on the Projects menu. Claudio
   can create that main folder for you, a folder called ClaudeProjects in
   [Windows] your user folder (recommended), or you can choose a folder you
   [Windows] already have.
   [Mac] your home folder (recommended), or you can choose a folder you
   [Mac] already have.
   [Windows] Two checkboxes, both ticked, put a shortcut to the folder on the desktop
   [Windows] and pin it to Quick access in File Explorer, so it is easy to find.
   [Mac] A checkbox, ticked, puts an alias to the folder on the desktop, so it
   [Mac] is easy to find.
   If you close this step without choosing,
   the Welcome window offers Continue setup, and otherwise asks again the
   next time Claudio starts. You can change the folder any
   [Windows] time from the Projects menu, and the shortcut and pin move with it.
   [Mac] time from the Projects menu, and the alias moves with it.

4. Optional features. Claudio offers voice input, for speaking to a Claudio
   window instead of typing, which is ticked; the Voice Assistant, for asking
   Claude something out loud from anywhere; and the
   Project Launcher, for opening projects from your phone. When you press Continue, a
   window downloads what the ticked features need, shows the progress and
   stays open until it is done. Everything here can be changed later in App
   settings.

[Mac] 5. Permissions. macOS asks before an app can use the microphone, stop
[Mac]    VoiceOver, hear when VoiceOver finishes, and so on. Setup asks for
[Mac]    the ones your features need, one at a time, each explained in a
[Mac]    window of its own before macOS asks: press Continue to allow it, or
[Mac]    Skip to leave it for later. First come the ones macOS asks about in
[Mac]    a dialog of its own, where you choose Allow: the microphone, System
[Mac]    Audio Recording and, for the Voice Assistant, your Documents folder.
[Mac]    Then the ones switched on in System Settings: Accessibility and, for
[Mac]    Self Drive, Screen Recording. For each of those, macOS's dialog
[Mac]    comes up in front; choose Open System Settings, and Claudio puts you
[Mac]    on its own switch in the list where it can. Turn it on, and the
[Mac]    window waiting in Claudio sees it, closes by itself and brings you
[Mac]    back to setup. When Screen Recording is turned on, macOS offers to
[Mac]    quit and reopen Claudio: choose Later, as Claudio reopens itself at
[Mac]    the end of setup. If Claudio is quit part way through anyway, setup
[Mac]    carries on where it was the next time it opens. System Settings is
[Mac]    closed again once setup has finished with it.

When the steps end, the Welcome window shows a summary: what was done, and
anything put off with where to do it later. Press Start Claudio to open your
projects folder; a short welcome is spoken and you can start typing.
[Mac] If a permission you gave works only once Claudio is reopened, as Screen
[Mac] Recording does, the summary says so, and Start Claudio reopens Claudio
[Mac] first.


## The main window

From top to bottom the window is: the menu bar, the conversation area, your
message box, the Send and Stop buttons, and the status bar.
[Windows] Your screen reader's status bar command reads the status bar: NVDA+End in
[Windows] NVDA, Insert+Page Down in JAWS, Narrator key and backslash in Narrator, and
[Windows] Status report (Ctrl+Shift+U) says it in any screen reader, even with the
[Windows] status bar turned off in App settings.
[Windows] If JAWS reads the status bar before and after every reply, its Screen Echo
[Windows] is set to All. Set it to Highlighted (Insert+S changes it) and the status bar
[Windows] is read only when you ask.
[Mac] VoiceOver reads the status bar where it is, at the bottom of the window,
[Mac] and Status report (Ctrl+Shift+U) says it from anywhere, even with the
[Mac] status bar turned off in App settings.
It holds five things in this
order: whether Claude is Ready or Working, how long the current reply has been
running, the permission mode, your usage, and the model with the effort level
when you have chosen one.

The usage reads as, for example, "context 34%, 5 hour 42%, week 18%". Context is
how full this conversation is, and it is the one you can do something about:
starting a new conversation empties it. The other two are your account's limits
and arrive with Claude's first reply in each window. The elapsed time counts in
half minutes. It is blank when Claude is not working and for the first 30
seconds of a reply, so a short reply leaves the status bar unchanged.

[Windows] The conversation area is a read-only text box holding the whole conversation.
[Windows] Each message starts with a line saying who it is from, such as Claude or You,
[Windows] and you read it with the arrow keys, say-all and your screen reader's other
[Windows] reading commands, as in any document. Tab moves between the conversation, the
[Windows] message box and the buttons.
[Windows]
[Windows] A text box has none of a web page's quick navigation, so the conversation has
[Windows] its own single-letter keys:
[Windows]
[Windows] - H: the next message.
[Windows] - 2: the next reply or thinking from Claude. 3: the next of your messages.
[Windows]   4: the next tool or system message.
[Windows] - I: the next list item. L: the next list.
[Windows] - Shift with any of these goes back instead.
[Windows]
[Windows] They work from the Send and Stop buttons too, and take you into the
[Windows] conversation: H goes to the first message and Shift+H to the latest.
[Windows]
[Windows] Any other letter, number or symbol typed in the conversation plays a short
[Windows] buzz, as it does nothing there: it usually means you meant to be in the
[Windows] message box, which Ctrl+E takes you to. The buzz can be turned off in App
[Windows] settings with the other sound cues.
[Windows]
[Windows] Links and code read as ordinary text. A code block starts with a line saying
[Windows] how many lines it has and ends with "End of code". With the cursor on a link,
[Windows] Enter opens it in your normal web browser and Claudio says so, since nothing in
[Windows] the window itself changes. With the cursor on code, Enter copies it. Ctrl+C
[Windows] with nothing selected copies the code or link at the cursor, a link as its
[Windows] address, except under JAWS, which keeps Ctrl+C for itself there.
[Mac] The conversation area is a web area holding the whole conversation, read
[Mac] with VoiceOver as you would read a web page. Each message is a heading
[Mac] saying who it is from: level 2 for Claude, level 3 for you, and level 4 for
[Mac] tools and system messages. Lists, tables and code blocks are real ones, so
[Mac] VoiceOver's own list and table commands work on them. Tab moves between the
[Mac] conversation, the message box and the buttons.
[Mac]
[Mac] To read in order, set the rotor to Navigation and use Up and Down Arrow with
[Mac] Quick Nav on, or use VoiceOver keys and Left or Right Arrow with it off;
[Mac] both go by heading, paragraph, list item and code block. With Quick Nav on,
[Mac] H and Shift+H move between messages, and the rotor's Headings list jumps
[Mac] straight to one. Ctrl+R goes to the start of Claude's latest reply.
[Mac]
[Mac] With Quick Nav off, single letters work from the Send and Stop buttons and
[Mac] take you into the conversation: H goes to the first message and Shift+H to
[Mac] the latest; 2, 3 and 4 do the same for Claude's replies, your messages, and
[Mac] tool and system messages. With Quick Nav on, VoiceOver keeps letters for
[Mac] itself, so use Ctrl+R or VoiceOver's own keys instead.
[Mac]
[Mac] A link opens in your normal web browser and Claudio says so, since nothing
[Mac] in the window itself changes. Each code block is followed by a Copy button,
[Mac] named with how many lines the code has, which puts the code on the
[Mac] clipboard.

[Windows] - Press Alt to enter the menu bar, then use the arrow keys, or press Alt plus a
[Windows]   menu's underlined letter (for example Alt+S for Sessions).
[Mac] - Claudio's menus are in the menu bar at the top of the screen. VoiceOver
[Mac]   keys and M (Control+Option+M) move there; then use the arrow keys.
[Mac]   Typing a menu's first letter works too, except from the conversation with
[Mac]   Quick Nav on: VoiceOver still takes letters as web page keys there, so C
[Mac]   for Claude says "Checkbox not found" (Safari does the same). Move to the
[Mac]   message box first, or leave the web area with VoiceOver keys, Shift and
[Mac]   Up Arrow.
- Enter sends your message. Shift+Enter starts a new line inside your message.
- To speak a message without it being sent, use the system's own dictation in
  the message box. It types what you say into the box and leaves it there, so
  you can pause as long as you like, check it, change it and send it yourself.
  [Windows] Windows+H starts and stops it.
  [Mac] Start it with the Dictation shortcut chosen under Keyboard in System Settings.
- Ctrl+E jumps to the message box. Ctrl+R jumps to the conversation.
- Ctrl+Shift+I inserts a file into your message: search the project for it,
  or browse any folder.
- Ctrl+Shift+Y copies a command or code block from Claude's latest reply, or
  from the message the cursor is in.
- Ctrl+Shift+L lists the links in Claude's latest reply, or in the message the
  cursor is in, to open one.
[Windows] - Ctrl+F finds text in the conversation, from the cursor. F3 and Shift+F3 move
[Mac] - Ctrl+F finds text in the conversation, from where VoiceOver is reading,
[Mac]   and VoiceOver reads the match. F3 and Shift+F3, or Ctrl+G and
[Mac]   Ctrl+Shift+G, move
  to the next and previous place it was found, going round from the end to the
  start.
- Ctrl+. stops whatever Claude is doing.
- Ctrl+Shift+T lists the commands and agents Claude has running in the
  background. Ctrl+B sends the command Claude is waiting on to the
  background, so you can talk to Claude while it runs.
- Ctrl+Shift+D shows Claude's to-do list for the job it is doing, and how
  far through it is.
- Ctrl+S saves the whole conversation as a plain text file.
- Ctrl+Shift+Z rewinds the conversation, Claude's file changes, or both, to
  before one of your messages.
- Ctrl+Shift+H lists the slash commands you can give Claude.
- F12 checks for a newer Claudio, and opens the offer when there is one.
[Mac] - Command and the key to the left of Z moves to your next Claudio window,
[Mac]   and with Shift to the one before, going round them all.
- In an approval dialog, Escape denies (the safe default). Allow for this
  [Windows] conversation (Alt+C) approves and stops Claude asking about that tool again
  [Mac] conversation approves and stops Claude asking about that tool again
  until the conversation ends. For a command it is Use Auto mode for this
  [Windows] conversation (Alt+U) instead, since allowing every command whatever it does
  [Mac] conversation instead, since allowing every command whatever it does
  is never safe: Auto mode still stops a risky one.


## Inserting a file

Press Ctrl+Shift+I. Type part of a file's name in the search box and the
matching files in the project are listed below it, closest first, each read
as its name and then the folder it is in. Claudio says how many match. Press
Down Arrow to reach the list, then Enter to insert the file. Choosing a folder
lists what is inside it instead. Typing nothing lists the project's top level.

For a file outside the project, choose Browse other folders. The standard
[Windows] Windows Open dialog opens, where you can choose one file or several.
[Mac] Open window opens, where you can choose one file or several.

Claudio adds each file to the end of your message as an @ followed by its
path, the same way you would name a file in the terminal, and says what it
inserted. Type the rest of your message and send it as usual.

Claude Code reads the file when the message is sent: a picture is sent to
Claude as a picture, and any other file as its text. The file can be in any
folder, and Claude needs no permission to read it. A file inside the project
is named from the project folder, so the path is short. To take an inserted
file back, delete it from your message before sending.


## Copying code and commands

When Claude gives you something to run or paste, you rarely want to select it
by hand. Press Ctrl+Shift+Y and Claudio copies it for you.

If Claude's latest reply contains exactly one command or code block, that goes
straight onto the clipboard and Claudio tells you what it copied. If the reply
contains several, a Copy code dialog opens listing each one, with a preview
underneath. Arrow through the list to hear what each one is, then press Enter
to copy the one you want. If the latest reply has no code at all, Claudio looks
back to the most recent reply that does, so an answer you have since asked a
follow-up question about is still reachable.

Pressed while you are reading the conversation, Ctrl+Shift+Y works on the
message the cursor is in instead of the latest reply, so you can copy from any
message you have arrowed to.

This covers both kinds of code: whole blocks, and a single command written
inside a sentence.

[Windows] While reading, you can also copy the code under the cursor without the
[Windows] shortcut: Enter copies it, and so does Ctrl+C except under JAWS. Copied text
[Windows] stays on the clipboard after you close Claudio.
[Mac] While reading, you can also copy a code block without the shortcut, with
[Mac] the Copy button after it. Copied text stays on the clipboard after you
[Mac] close Claudio.


## Background tasks

Claude can start work that carries on after its reply: a long build, a test
run, a development server, or an agent researching something. Claudio says
when one starts, and when it finishes, fails or is stopped, with its own sound
(failures use the error sound). Speak responses decides whether the start and
the finish are spoken; the sound and a line in the conversation come either
way.

Press Ctrl+Shift+T for the Background tasks dialog. Each task is one line in
the list: what it is, its name, and whether it is still running and for how
long, or how it ended. Running tasks come first. View output (or Enter) shows
the end of what a command has written, up to the last 8 KB, and pressing it
again later shows the latest. Agents have no output to show; their results come
back through the conversation. Stop task ends the selected one, and its line
changes to say so.

When Claude is waiting on a slow command, Ctrl+B sends it to the
background. Claude stops waiting, carries on, and you can talk to it while the
command runs. Claude Code also does this by itself with a command that runs a
long time, and Claudio says so when it happens.

Background tasks belong to the conversation. Starting a new one, resuming
another, or closing the window ends them.
[Windows] So does a Claude Code update that has to pause Claude, and Claudio says how
[Windows] many it stopped.


## Rewinding

Rewind takes you back to before one of your messages, as if you had never sent
it. You can rewind the conversation, Claude's file changes, or both. This is
the terminal's rewind, without the picker.

What it is for: say you ask Claude to add a setting, and it builds a whole new
window when you wanted a checkbox in an existing one. You correct it twice, and
it keeps half following its first idea, because the wrong approach is still in
what it remembers. Telling it to forget does not remove anything: the wrong
turns still take up the conversation, and keep pulling it back. Rewind instead
to before your first request, and that message comes back to the message box.
Add "as a checkbox in the existing Settings window", send it, and Claude starts
clean. Rewind the files too, and what it changed is put back.

Press Ctrl+Shift+Z. A list of your messages opens, newest first. Choose the
message to go back to. Claudio then checks what that means and shows it before
anything happens: how many files Claude changed since then, how many lines, and
each file's name. The buttons are Cancel, Rewind conversation and files, Rewind
conversation only, and Undo file changes only; if no files changed, there is
just Rewind the conversation. Cancel is the default, so pressing Enter there
changes nothing.

Rewinding the conversation reloads it up to just before that message, and puts
the message in the message box for you to change and send. Anything you had
already typed stays, after it. Once you send a new message, the part you went
back over is gone for good; if you rewind and send nothing, the saved
conversation is left whole. Rewinding to your very first message starts a new
conversation, and the old one stays under Resume a conversation.

Only file changes made with Claude's file tools are undone. Anything a command
changed, such as a file it deleted or a git operation, stays as it is. Undoing
the files alone leaves the conversation as it is, so Claude is not told: say so
in your next message if it matters. Rewind works in a resumed conversation too,
back past the point where you resumed it. It is not available while Claude is
working.


## Talking to another project

Claude in one project can send a message to Claude in another project that is
open on this PC. Use it when work in one project needs something done in
another: you have just released an app, say, and its website is a project of its
own. Ask in your own words, such as "tell Website that version 2 is out and ask
it to update the download page". Claude writes the message, so say what it
should cover.

The other project has to be open. If it is not, ask Claude to open it first,
which works for any project in your projects folder. It opens in its own window
as usual.

The other project does the work in its own window, with its own conversation,
instructions and permission mode. The Claude you asked cannot see that
conversation or control it, only whether it is busy. Ask it to get a reply, or
to tell you when the other project has finished.

A message from another project does not count as your approval. If the other
project needs a yes from you, it asks in its own window, so go there to answer.


{_only("Windows", selfdrive_guide.text("Windows"))}
{_only("Mac", selfdrive_guide.text("Mac"))}


## Projects menu

Your projects come first, one item each, so opening the menu lands on the first
of them and typing a project's first letter goes straight to it. Nothing above
them can take a letter from a project.

Below a separator are two more items.

- Assistant (Ctrl+Shift+A): open the Claudio Assistant, for quick
  questions that do not belong to a specific piece of work. It works in a
  folder of its own called Claudio Assistant in your Documents folder, kept
  apart from your projects, so these conversations are saved and can be
  resumed like any other but never touch a project's files. The CLAUDE.md
  file there holds its standing instructions, which you can edit.
  It is the same Assistant the voice key reaches when you start with Hey
  Claudio, so a question asked out loud and the answer you read here are one
  conversation.
  [Windows] With the Voice Assistant on, closing its window puts it back
  [Windows] in the notification area and it keeps answering out loud; with the Voice
  [Windows] Assistant off, closing it closes it for good.
  [Mac] With the Voice Assistant on, closing its window puts it back in the
  [Mac] menu bar and it keeps answering out loud; with the Voice Assistant off,
  [Mac] closing it closes it for good.
- Project folder actions: a submenu holding everything to do with setting
  projects up, so it stays out of the way of the list.

  - Create new project (Ctrl+Shift+N): create a new empty folder inside your
    projects folder and open it as a project. If you have not set a projects
    folder yet, Claudio asks for one first.
  - Open folder as project: open any folder on your computer as a project
    in a new window. Use this for folders outside your main projects folder.
  - Set projects folder: choose the one root folder that holds all your
    projects. Claudio then lists the subfolders on this menu so you can jump
    straight into any project.
    [Windows] A desktop shortcut or Quick access pin Claudio made for the old folder
    [Windows] moves to the new one.
    [Mac] A desktop alias Claudio made for the old folder moves to the new one.
  [Windows] - Open projects folder in File Explorer: shows the projects folder in File
  [Windows]   Explorer.
  [Mac] - Open projects folder in Finder: shows the projects folder in Finder.

Opening a project normally gives it its own window, so you can keep several
projects going at once. The one exception is when the current window is sitting
on the projects folder itself rather than on a project: then it switches to the
project you chose instead of opening another window.

Claudio says it is opening the project, and the new window comes to the front
when it is ready. If you go on typing in the window you are in, you stay there
instead: the project opens behind it, and Claudio tells you when it is ready.


## Sessions menu

Your conversations in the current project.

- New conversation (Ctrl+N): clear the chat and start fresh in the same
  folder, the same as typing /clear. If the chat has anything in it, Claudio
  asks first, so a stray keypress cannot clear it. The old conversation stays
  saved and can be resumed.
- Continue last conversation (Ctrl+Shift+C): reload the most recent conversation
  in this folder and carry on where you left off.
- Resume a conversation: choose an earlier conversation from a
  list and reopen it. This is Claudio's accessible replacement for the
  terminal's resume picker. If Claude is still working, this and Continue last
  conversation ask first, since opening another conversation stops the reply.
- Save conversation as text (Ctrl+S): save the whole conversation as a plain
  text file, every message in full, tool output included, whatever the
  conversation is showing. It offers your Documents folder rather than the
  project, so a saved conversation is not committed with the project's files.
- Remote Control this conversation (Ctrl+Shift+R): an on and off switch
  that lets you carry on this window's conversation from the Claude app on your phone, or from
  claude.ai/code in a browser. Typing /rc or /remote-control in the message
  box does the same. The first time you switch it on, a window explains what
  it does; after that it switches silently.
  When it is on, the conversation is listed under Code in the app as Claudio,
  the folder's name and this PC's name, for example "Claudio: Hydra on
[Windows]   Surface", so the same project open on two PCs is told apart. The PC's name
[Mac]   MacBook", so the same project open on two PCs is told apart. The PC's name
  is set on the Phone tab of App settings. Also, the session link is copied
  to the clipboard, and the window's title says "Remote Control on", so you
  hear it whenever you switch to the window. The window keeps working as
  normal: a message sent from either place runs here, appears in the
  conversation as "You, remotely", and its reply is spoken as usual. When Claude needs your
  approval, the request appears in both places, and whichever you answer first
  counts; the other one closes itself. Remote Control stays on until you turn
  it off, close the window or change folder. Starting a new conversation,
  resuming one or rewinding keeps it on, and the phone carries on in the same
  place in the Claude app. It works on every Claude subscription (Pro, Max,
  Team or Enterprise; on Team and Enterprise an owner must switch it on first)
  and needs a claude.ai sign-in rather than an API key; if it is not available,
  Claudio reads you Claude's reason.
- Insert a file (Ctrl+Shift+I): search the project for a file, or choose one
  from any folder, for Claude to read when your message is sent. Pictures are
  sent as pictures. See Inserting a file above.
- Copy code from Claude's reply (Ctrl+Shift+Y): put a command or code block
  from Claude's latest reply straight onto the clipboard, with no selecting.
  See Copying code and commands above.
- Open a link from Claude's reply (Ctrl+Shift+L): list the links in Claude's
  latest reply, or in the message the cursor is in, and open the one you
  choose in your web browser.
- Background tasks (Ctrl+Shift+T): list what Claude has running in the
  background, read a command's output, or stop one. See Background tasks
  above.
- To-do list (Ctrl+Shift+D): Claude's list of steps for a longer job, each
  numbered and marked done, in progress or to do, with how many are done first. Claude
  makes one only when a job has several steps; with none, Claudio says so.
  Typing /todos does the same.
- Rewind (Ctrl+Shift+Z): go back to before one of your messages, in the
  conversation, Claude's file changes, or both. See Rewinding above.
- Find in the conversation (Ctrl+F): find text in the conversation, starting
  [Windows] from the cursor. Find next (F3) and Find previous (Shift+F3) move between
  [Mac] from the cursor. Find next (F3 or Ctrl+G) and Find previous (Shift+F3 or Ctrl+Shift+G) move between
  the places it was found, going round from the end to the start.
  [Windows] It works the same with every screen reader, including NVDA, whose own find
  [Windows] does not search a text box.
[Windows] - Exit (Alt+F4): close the window.
[Mac] - Quit (Command+Q), on the application menu: close the window.


## Claude menu

Your account, updates, and how Claude behaves. Several items here cover things
the terminal does with interactive commands that do not work through Claudio's
engine, so Claudio provides its own accessible versions.

- Check for Claude Code updates: check for a newer Claude Code version. A
  window opens while it checks, and its title then says the answer. When
  there is an update, Install installs it in the same window and Cancel
  leaves it; when there is none, Close. While it installs, the only button
  is Please wait, which says how long it has been going. If the check itself
  fails, Update anyway runs the updater regardless, and it explains anything
  that goes wrong. Claude Code installed with Anthropic's own installer is
  checked too, even though it updates itself, since its own updates can fall
  behind. This also installs Claude Code if it is missing. It is Claude Code that it
  updates, the program Claudio runs, not Claudio itself. Claudio's own version
  has Check for Claudio updates, F12, on the Help menu.
  [Windows] Claude Code from npm or winget cannot be replaced while it is running, so
  [Windows] Claudio pauses Claude in every window while it updates. Each conversation
  [Windows] carries on when the update finishes, and anything you type meanwhile is
  [Windows] sent then. You cannot start a new conversation, resume one or rewind until
  [Windows] it has finished, and any background tasks are stopped.

  Claudio also checks that Claude Code is working: after an update, when you
  sign in or change account, when Claude does not start, and when a window
  opens after Claude Code has changed. It says nothing if all is well. If
  Claude Code does not answer, is too old, cannot say who is signed in, or is
  installed more than once, a window says so and how to put it right. Where
  Claudio can remove an extra copy, there is a Remove button for it, and
  nothing you have done is lost. If you keep both, it does not ask about them
  again.

- Claude Code installation report: how Claude Code is installed on this PC.
  Use it when an update will not work, or when somebody helping you needs to
  know what your machine actually has. It is a
  [Windows] text box you can read line by line, or copy with Control+A then Control+C.
  [Mac] text box you can read line by line, or copy with Command+A then Command+C.
  When a check or an update fails, its Details button opens the same report.
  What the updater printed is kept in claude_update.log, in
  [Windows] the logs folder under Claudio in your local app data.
  [Mac] the Claudio folder in the Logs folder of your Library.

- Account and usage: a submenu holding your account and your usage.

  Account info shows which Claude account you are signed in as, plus your
  plan, organisation and how you signed in. Read-only; opens in a navigable
  dialog.

  Log in or change account: sign in, or switch to a different Claude account,
  the same way as during setup above. If you are already signed in, it first
  asks whether to keep that account, and Switch account opens your browser to
  sign in with a different one. If a conversation is open, it is kept,
  and you start a new one (Ctrl+N) to use the new account; otherwise Claudio
  moves onto it straight away. The Sign in window also has "Use a terminal
  instead". The in-app sign-in is for a Claude subscription (Pro, Max, Team or
  Enterprise); the terminal asks which kind of account you have, so use it for
  an Anthropic Console account billed by API usage, a cloud provider, or a
  company single sign-on.

  Usage summary (Ctrl+U) says how full this conversation's context is, then
  how much of your five hour and weekly limits is used and when each one
  resets. When the context gets near full, Claude compacts the conversation,
  so this tells you when that is coming. The limit figures arrive with
  Claude's replies whenever they change, so they are as fresh as the last
  reply in this window, and before the first reply there are none yet.
  Claudio also tells you, without being asked, when you are getting close to
  a limit and when you reach one.

  Usage details shows Claude Code's own usage report in a window you can
  arrow through: each limit, including any for a single model, when it
  resets, and what has been using it most on this PC over the last day and
  week. It is for the account Claudio is signed in with.

  Context details shows what is taking up this conversation's context: the
  system prompt, tools, MCP servers, memory files, skills and messages, each
  with its size, one line each.

  Both are the real /usage and /context commands, so Claude can see what
  they show and you can ask about it, for example which MCP server to switch
  off. That also means the output stays in the conversation's context.
  Chosen while Claude is working, they open once it is free.

  Open usage page in browser opens your Claude account usage page, for detail
  the others do not include, such as extra usage spending. The page shows
  usage for whichever Claude account your browser is currently signed into,
  which is not necessarily the account Claudio itself is using. If the two
  differ, check Account info first.

- Status report (Ctrl+Shift+U): says everything the status bar shows,
  in one go: whether Claude is ready or working, how long the current reply
  has been running, the permission mode, your usage and the model.
  [Windows] Your screen reader's own status bar key works too, whether or not the
  [Windows] window is maximised.

- MCP servers (Ctrl+Shift+M): MCP servers give Claude extra tools, such as
  reading your email or your calendar. They come from your own settings,
  from plugins, and from the connectors on your claude.ai account. This
  lists every one Claude has in this conversation, connected ones first,
  saying whether it is connected and how many tools it has. The Details box
  below the list says why a server failed and names its tools.

  Switch off stops Claude using a server in this project, and its tools stop
  taking up the conversation's context, which Context details shows. It
  stays off in this project until you switch it on again; other projects
  are not affected. Reconnect tries a server that failed again. Claudio's
  own servers are listed but cannot be switched off.

  Servers that need you to sign in share the last line of the list. Sign in
  asks which one, when there is more than one, and opens its sign-in page in
  your browser. Sign in there and come back: Claudio says when the server
  has connected. A claude.ai connector, and a server Anthropic hosts for a
  plugin, is connected at claude.ai instead, under Settings, Connectors, and
  Sign in says so.

  Add server adds one. Give it a name of letters, numbers, hyphens and
  underscores, then choose its kind. A program on this PC takes the command
  that starts it, as the server's instructions give it, for example
  npx -y followed by the package name.
  [Windows] Claudio runs npx and other batch files through cmd /c for you, as Windows
  [Windows] needs.
  A web address takes the server's address. Environment variables, or for a web address headers,
  go one per line. Applies to chooses this project only, all your
  projects, or this project's .mcp.json file, which is shared with anyone
  else who uses the project. Claude can use the new server straight away.

  Add from JSON is for instructions that give a block of JSON to copy, for
  Claude Desktop, VS Code or Claude Code. Paste the whole block, from the
  first brace to the last. If it has the server's settings but not its
  name, type a name for it. Every server in the block is added, one after
  another, and each is said as it is added.

  Remove takes a server out of your settings or the .mcp.json file, after
  asking. Claude Code keeps a server it has started until the conversation
  ends, so Claude can still use it until then, and a new conversation does
  not have it. Servers from plugins and claude.ai connectors are managed
  there, so they cannot be removed here.

  A server can ask you for something partway through a task, such as a
  detail it needs or a choice between options. Claudio shows the request
  as a form, with one field for each thing asked and focus on the first.
  Each field's label says whether it is required, any limits on it, and
  what the server says it is for. Submit sends your answers; if one does
  not fit, Claudio says why and puts you back on that field. A request with
  nothing to fill in is a question to confirm, with Accept instead of
  Submit. Decline tells the server no, and Cancel, or Escape, closes the
  form without answering. A server that needs you to visit a web page, such
  as to sign in, shows the page's address first, with Open page, Decline
  and Cancel. Neither window has a default button, so the Enter that
  approved the tool cannot send the form by accident.

- Permission rules: lists the rules that decide what Claude may do without
  asking you, grouped as allowed without asking, always asks first, and
  never allowed. Each rule is read in plain words where Claude Code has
  them, then as it is written, then where it comes from: your user
  settings, the project's settings, Claudio's start-up options, or an
  approval you gave in this conversation. A saved rule names the settings
  file it is in, which is where you change it; this window only reads.
  Typing /permissions does the same.

- Stop what Claude is doing (Ctrl+.): interrupt Claude's current reply or a tool
  it is running. Same effect as pressing Escape in the terminal. You can also
  do this from the Stop button itself: while Claude is busy it reads "Claude is
  working. Press Enter to stop.", and pressing Enter or Space while it has focus
  stops Claude, the same as Ctrl+. How long the reply has been running is in the
  status bar rather than on the button, so the button's name does not change
  under you while you are standing on it.

- Send the running command to the background (Ctrl+B): when Claude is
  waiting on a slow command or agent, let it carry on in the background so
  Claude stops waiting and you can talk to it. See Background tasks above.

- Permission mode: how much Claude checks with you before acting. These are
  Claude Code's own modes, with the same names as in the Claude app. Manual asks
  for approval on each tool. Accept edits auto-approves file edits but still
  asks for other tools. Plan makes Claude propose a plan without changing
  anything. Auto lets a second model check each action instead of you, and
  still asks before anything risky. Auto is the mode Claudio and the voice
  assistant start in until you choose another. It needs a recent model, and your organisation can turn
  it off. Then Claude starts in Manual: if you chose Auto, Claudio tells you
  each time; if you never chose a mode, Claudio stays in Manual from then on
  without saying so. Bypass permissions and Don't ask both stop the asking,
  in opposite ways. Bypass permissions runs every tool without checking with
  you, so use it only when you are sure. Don't ask refuses any tool that is
  not already allowed in your Claude Code permission settings, so Claude
  works only with what you have approved in advance. This replaces
  the terminal's /permissions picker. Ctrl+P, or Next mode at the top of this
  menu, moves through Manual, Accept edits, Plan and Auto and says the new
  mode. It never selects Bypass permissions or Don't ask; from either of those
  it returns to Manual. Ctrl+Shift+P, or Toggle Bypass permissions, asks you to
  confirm and then turns Bypass permissions on; pressed again, it returns to
  Manual. If Claude Code will not take a mode, because your settings or your
  organisation do not allow it, Claudio tells you why and names the mode you
  are still in. When the mode changes without you choosing it here,
  for example from your phone under Remote Control, or when Claude leaves Plan
  after you approve a plan, Claudio says the new mode.

- Model: choose which Claude model answers, or leave it on Default to use the
  model named in your Claude Code settings or, if they name none, your
  account's default. Default says which model that is. The list comes from Claude Code itself, so
  it always matches what your account offers. An item marked latest moves to
  each new release of that model; the others stay on one version. This
  replaces the terminal's /model picker.

- Effort: how hard Claude works on each reply. Low is the fastest and uses the
  least of your plan; Medium suits routine work; High is Claude's usual level;
  Extra high and Max think longest, for the hardest problems, and use the most.
  Default leaves it to your Claude Code settings. Levels the chosen model does
  not offer are unavailable, and the whole menu is unavailable for a model
  with no effort setting, such as Haiku. A change applies to the running
  conversation straight away. This replaces the terminal's /effort command.


## Tools menu

The features that run in the background, and the app's preferences.
Self Drive has no menu item: ask for it in the conversation. See Self Drive
above.

{_VOICE}

- Project Launcher: opens a dialog that says what the launcher is, whether it
  is on now, and turns it on or off. The same switch as "Start the Project
  [Windows] Launcher when you sign in to Windows" on the Phone tab of App settings. It
  [Mac] Launcher when you log in to your Mac" on the Phone tab of App settings. It
  needs a projects folder.
  [Windows] The launcher is a Claudio window that waits, hidden, in the notification
  [Mac] The launcher is a Claudio window that waits, hidden, in the menu bar
  area on your projects folder with Remote Control on. In the Claude app,
  open "Claudio: Project Launcher on" and this PC's name under Code; it starts with a list
  of your projects. Ask it to open one, for example "open Hydra". The
  project opens in its own window on the PC with Remote Control on, and
  appears in the Code list as "Claudio: Hydra on" and the PC's name within a
  few seconds; switch to it there, because the launcher itself only opens
  projects: anything else you say to it gets the list again. It cannot
  read, change or run anything in them, and nothing said to it is saved
  with a project. Its own conversation stays in the Code list
  for as long as the launcher is switched on, so it is not a conversation
  left over from a window you closed. If that project is already open on the PC,
  it is not opened twice: Remote Control is switched on in the window that
  has it, and you carry on its conversation from your phone. Asking any
  window to open a project works too,
  and the new window gets Remote Control only when the asking window has it
  on.
  [Windows] To check on the launcher from the PC, press Windows+B for the notification
  [Windows] area, find Claudio in the background, and press the context menu key for
  [Windows] Project Launcher status. The icon's name says what it is running for: the
  [Windows] Project Launcher, the Voice Assistant, or voice input for your open
  [Windows] Claudio windows, which keeps it there while any window is open.
  [Mac] To check on the launcher from the Mac, open Claudio's icon among the menu
  [Mac] extras on the right of the menu bar (VoiceOver keys and M, then M again)
  [Mac] and choose Project Launcher status.
  Its menu always offers Open the Assistant. It says whether your phone can reach
  the launcher and under what name, and lists the projects it was asked to
  open, newest first, with what became of each. Its buttons copy the session
  link, show the launcher's conversation, for when the phone says a project
  could not be opened, or turn the launcher off.
  [Windows] Closing the conversation window puts it back in the notification area,
  [Windows] Alt+F4 included.
  [Mac] Closing the conversation window puts it back in the menu bar.
  Exit Claudio
  in the background, on that menu or the launcher's Sessions menu, ends the
  launcher and the Assistant together; Exit inside the Assistant's own window only closes that window.
  To turn just one feature off, use this menu. The PC must
  stay awake; a locked screen is fine.

- App settings (Ctrl+Comma): the app's preferences,
  [Windows] on nine tabs: General, Audio cues, Self Drive, Phone, Voice, Listen lock,
  [Windows] Voice Assistant, Advanced screen reader and Troubleshooting.
  [Windows] Control+Tab moves to the next tab and Control+Shift+Tab to the previous one.
  [Mac] on ten tabs: General, Audio cues, Self Drive, Phone, Voice, Listen
  [Mac] lock, Voice Assistant, Advanced screen reader, Permissions and Troubleshooting. The tabs are at the
  [Mac] top of the window, where VoiceOver reads them as a tab group.
  [Mac] Command+Shift+Right bracket moves to the next tab and Command+Shift+Left
  [Mac] bracket to the previous one, as in most Mac apps; they work without
  [Mac] Shift too. Control+Tab moves between controls on a Mac, not tabs.
  - Claude's tool calls in the conversation (Ctrl+Shift+F moves to the next
    level): how much of Claude's work the conversation shows.
    Responses only, the default, shows only the back-and-forth conversation.
    One line for each tool adds a line for each thing Claude does, such as
    "Running: pytest" or "Editing engine.py", with each result cut to its
    first line and how many lines it has. Everything shows tool output in
    full.
  - Still show Claude's thinking: on by default, so Responses only and One
    line for each tool keep Claude's thinking in view. Claude occasionally
    answers you there instead of in its reply. Turn it off to hide thinking
    as well. Everything always shows it.
  - Speak each reply aloud (Ctrl+Shift+S): read each of Claude's replies aloud
    automatically as it arrives, through your screen reader. Thinking that is
    shown is read too, starting with the word "Thinking". So are tool requests
    and tool results while they are shown: a result is read as its
    first line and how many lines it has, starting with the word "Result". On
    by default.
    Turn it off if you would rather read replies yourself at your own pace.
  [Windows] - Play sound cues (Ctrl+Shift+Q): short beeps for working, reply ready, approval
  [Mac] - Play sound cues (Control+Shift+Q): short beeps for working, reply ready, approval
    needed and error, so you can tell what is happening without reading the
    status line. While tool calls are shown, a soft tap plays each time
    Claude uses a tool. You can choose which individual cues play, which sound the
    recurring "still working" tick uses (arrowing through the styles plays each
    one so you can hear it), and how loud cues are when Claudio is not the
    foreground window.
  - Let Claude drive apps when you ask it to: on by default. Turn it off and
    Claude will not start a Self Drive from the conversation.
  - When you do not say how, a drive runs as: the mode a drive started from
    the conversation uses when your request does not say. See Self Drive.
  - Show full path in window title: off by default, so the title carries the
    [Windows] project's folder name, which comes first so that Alt+Tab says it straight
    [Mac] project's folder name, which comes first so that the window's name says it straight
    away. Turn it on when you have projects with the same name
    in different places and need the whole path read out.
  - Show the status bar: on by default. Turned off, the status bar is hidden
    and your screen reader's status bar command finds nothing, but Status
    report (Ctrl+Shift+U) still says everything it holds. Turn it off if your
    screen reader reads the status bar every time it changes and its own
    settings cannot stop it.
    [Windows] Under JAWS, set Screen Echo to Highlighted first (see The main window).
  [Windows] - Colour theme: Follow Windows (the default), Light or Dark. It colours the
  [Windows]   conversation, the title bar, the menus and the status bar straight away,
  [Windows]   and every dialog from the next one you open. Message boxes stay light.
  [Mac] - Colour theme: Follow macOS (the default), Light or Dark. The whole app
  [Mac]   changes straight away.
  - Check for updates when Claudio starts: on by default, so Claudio looks
    once as it starts, which is the first project window you open. Turned
    off, it looks only when you ask. F12, or Check for Claudio updates on the
    Help menu, always works, and nothing is ever installed without you
    choosing it.
  [Windows] - Advanced screen reader: two switches for how the conversation works with
  [Windows]   JAWS and Narrator, both on. With the first, Narrator reads the cursor
  [Windows]   moving in the conversation by itself, rather than Claudio reading it as
  [Windows]   well. With the second, moving into the conversation under JAWS or
  [Windows]   Narrator reads the line at the cursor, which NVDA does by itself. Leave
  [Windows]   them on unless an update to your screen reader makes a line read twice,
  [Windows]   or not at all.
  [Mac] - Advanced screen reader: two switches for screen readers on Windows, which
  [Mac]   change nothing on a Mac.
  [Mac] - Permissions: a button for each thing macOS asks before Claudio can
  [Mac]   use, such as the microphone or Accessibility, saying permission
  [Mac]   granted or permission not granted. Press one not granted to hear why
  [Mac]   it is needed and grant it.
  - Log message stream to a file (troubleshooting): off by default. If replies
    ever seem to arrive one behind, turn this on to write the raw message
    stream to a log file that helps diagnose the problem, then send it on.
    Leave it off for normal use.
  - Log focus changes to a file (troubleshooting): off by default. If your
    screen reader reads something nobody asked for, or focus lands somewhere
    unexpected, turn this on to write where focus went and what was announced
    to a log file, then send it on. It includes Claude's replies, so leave it
    off for normal use.
  - Keep the words of voice input and spoken approvals in the voice log
    (troubleshooting): off by default, so the voice log notes only how long
    each thing you said was. Turn it on when a problem with voice needs the
    words themselves, then send the log on.
  [Windows] The Ctrl+Shift+Q, Ctrl+Shift+S and Ctrl+Shift+F shortcuts keep working
  [Mac] The Control+Shift+Q, Command+Shift+S and Command+Shift+F shortcuts keep working
  anywhere in the app; App settings is just the discoverable home for the same
  choices.


## Help menu

- User guide (F1): this document.

- Claudio tutorial: opens, in your browser, a step by step guide by Laurent de
  Fontenay that takes you from installing Claudio to planning, building and
  testing a small game with Claude.

- Commands (Ctrl+Shift+H, or type /help and send it): every slash command
  you can give Claude in this conversation, including your skills and
  plugins, with what each one does. Focus starts in a search box: type part
  of a name or a word from what it does, and the list narrows to the
  matches; you hear how many there are and the best one. Down arrow moves
  into the list, and the box below it says what the selected command does,
  where it comes from and what can be typed after it. Use, or Enter, puts
  the command at the start of your message, keeping anything you had
  already typed, ready to add to and send. A few terminal commands, such as
  /rewind and /resume, cannot be typed here; for those Claudio does the
  same job from a menu, and Use opens it.

- Check for Claudio updates (F12): ask whether a newer Claudio exists.
  Claudio also looks each time it starts, and when it finds one it opens the
  same dialog in the Claudio window, once that window is in front and Claude
  is not replying, rather than a notification you might miss. It never
  installs anything by itself. Pressing F12 opens a dialog that tells you which
  version you are on, which one is on offer, how old it is, and what changed,
  and then offers three buttons: Install now, Skip this version, and Later.
  Later leaves the offer waiting, so F12 opens it again straight away.
  Skip this version means this exact version is never mentioned again, though
  F12 still offers it; the next release after it is a fresh decision.
  Install now keeps the same dialog open and turns it into a progress view:
  a progress bar and a Cancel button, while each stage is said aloud:
  downloading, checking the file, and that Claudio is about to close. Cancel
  stops the download while there is still something to cancel. It downloads the installer, checks it is the file Claudio was promised, then
  closes every Claudio window, installs, and opens this window again, in
  front. Once it has settled, a dialog says which version you are now on and
  asks whether you would like to support Claudio's development: Support this
  project opens that page in your browser, and Close or Escape leaves it. It
  appears once for each update. A reply in progress
  stops, but the conversation is kept, and the window reopens in it. If
[Windows]   Claudio, or a program started from it, cannot be closed, Setup stops before
[Windows]   changing anything and says what to close; your installed Claudio is left as
[Windows]   it was. Whether
[Mac]   a Claudio window will not close within a minute, or the new version
[Mac]   cannot be put in place, nothing is changed: your installed Claudio is
[Mac]   left as it was and opens again, and it then says the update did not
[Mac]   install. Whether
  Claudio looks as it starts is on the General tab of App settings.

- Support this app: opens the page about supporting Claudio's development in
  your browser.

- About: what Claudio is, what it is for, how it compares to the terminal, and
  the version you are running.


## Typing terminal commands

Built-in commands that do not need an interactive picker can be typed straight
into the message box as a message, for example /compact, /clear, /usage and
/context, whose output appears in the conversation. Commands, on the Help menu
(Ctrl+Shift+H), lists every one you can type. Commands that rely on the
terminal's own interactive picker or display, such as /model and /config, do
not work that way; use the Claude menu items above instead.


## Working remotely and on other machines

Claudio runs on the desktop of the machine you are sitting at and works on that
machine's files. If you ask Claude to log into another server (over SSH) and do
something there, that works exactly as in the terminal, because Claude runs the
command for you. What Claudio cannot do is be reached from another computer the
way a terminal can: for connecting into a machine from elsewhere, or for
headless machines with no screen, use the Claude terminal over SSH. Install
Claudio on each machine you actually sit at and you will rarely need this.
"""  # noqa: S608


# The guide as this system shows it.
GUIDE = for_system(GUIDE_TEXT)


class UserGuideDialog(DocumentDialog):
    def __init__(self, parent):
        super().__init__(
            parent, "Claudio user guide", "User guide", "&Guide:",
            GUIDE, (640, 560),
        )
