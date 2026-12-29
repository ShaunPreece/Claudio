# Changelog

What changed in each release of Claudio, newest first.

This file is the single source: the build script extracts the section matching
the version being built and shows it in the installer, so release notes are
written once and cannot drift from what ships.

## 1.2.1 - 29th December 2026

- Fixed: on a PC with an Arm processor, Claudio could stay closed after
  updating itself. It now opens again on the project and conversation you
  updated from. The first update from 1.2.0 can open without them.
- Fixed: after uninstalling Claudio, keeping your settings and installing it
  again, the Project Launcher and the Voice Assistant read as on but no longer
  started when you signed in. Opening Claudio now puts that right.
- Fixed: with Windows scaled up, some dialogs, the Commands window among them,
  could be taller than the screen. Every dialog now opens within it.
- Fixed: in Self Drive, looking for words in one long text box brought back
  everything in the box. Only the lines with those words come back now, and a
  long box is no longer read twice. The search also reaches ten times further
  into the box, and says when there was more it did not reach.
- Fixed: with Windows scaled up on a small screen, the end of the model's
  name and effort in the status bar could be cut off on screen.
- Changed: a project you open always comes to the front when it is ready. If
  you went on typing, it used to open behind the window you were in.
- Fixed: typing as "Folder already open" appeared could answer it and open the
  project a second time. Letters no longer choose its buttons.
- Fixed: cancelling "Folder already open" still opened the second window, which
  took the keyboard for a moment and then closed itself. It no longer appears.
- Changed: Claudio's program file now tells Windows its name, version and
  publisher.

## 1.2.0 - 26th December 2026

- Fixed: updating no longer fails with "Claudio could not be closed" when
  the background Claudio from an earlier beta keeps running. Setup now ends
  a Claudio that stays open after being asked to close.
- New: typing in the conversation plays a short buzz for any key that does
  nothing there, so a message typed while still in the conversation is
  noticed. The single-letter keys, such as H, are unchanged. The buzz is
  among the sound cues in App settings.
- New: Claudio checks the Claude Code on your PC when setup signs you in,
  when you choose Log in or change account, when Claude does not start, after
  a Claude Code update, and when a window opens after Claude Code has changed.
  If Claude Code does not answer, is too old to use, cannot say who is signed
  in, or has a second copy installed, Claudio says so with the fix. A second
  copy can be removed from there, and nothing you have done is lost. If you
  keep both, Claudio does not ask about them again.
- New: opening a project from the Projects menu says so at once, as its
  window can take a moment. If you go on typing meanwhile, the new window
  opens behind and you stay where you are, and Claudio now tells you when it
  is ready to switch to.
- Fixed: a message sent before or after Claude did not start was said to be
  waiting for Claude, and was never sent. It now goes back in the message
  box, and Claudio says how to try again.
- Fixed: a Claudio opened by its own installer, or after an update, could not
  follow some folder links on your PC, and nor could the programs Claude ran.
  Some tools failed, or Claude Code could seem to be missing, until Claudio
  was next opened another way.
- Fixed: on a Mac with Claude Code from Homebrew, Claudio said it could not
  check for a Claude Code update whenever there was one.
- Fixed: the status bar could say Ready while Claude was working, if a
  message came from your phone while a conversation was loading.
- Fixed: after Alt+Tab back to Claudio, the screen reader sometimes said
  nothing for the keys you pressed, because Windows' app switcher reported
  itself in front after Claudio. Claudio now tells the screen reader where
  the focus is again.
- Fixed: starting a new conversation while Claude was paused for a Claude
  Code update cleared the window, but the old conversation carried on once the
  update finished. Claudio now asks you to wait for the update.
- Fixed: background tasks stopped by a Claude Code update were still listed
  as running afterwards. They now leave the list, and Claudio says how many
  were stopped.
- Fixed: pressing Continue to sign in no longer leaves the Sign in window not
  responding on some installs of Claude Code. A command that took too long
  could keep Claudio waiting for good; it is now stopped at its time limit.
- Fixed: on a Mac, Self Drive reading a table row in full now gives every
  cell. The row's name stops after three cells, and the rest were never read.

## 1.1.1 - 23rd December 2026

- Fixed: if you are already signed in, setup and Log in or change account ask
  whether to keep your account, and open on Keep this account. They used to
  show the Sign in window, which read as if you had to sign in again.

## 1.1.0 - 23rd December 2026

- Fixed: Check for Claude Code updates now checks Claude Code installed with
  Anthropic's own installer, and offers the update when there is one. It used
  to say Claude Code updates itself, even when those updates had stopped and
  it was weeks behind.
- Fixed: voice input and the listen lock now notice that you have stopped
  talking when your microphone picks up small noises, such as breathing,
  clicks or a cable rubbing. Each noise used to start the wait again, so
  Claudio could go on listening.
- Fixed: with a wired headset, you now hear the tone that says Claudio is
  listening, and all of "Listen lock on". Many headsets go silent for a
  moment as their microphone opens, and that swallowed them. The microphone
  still opens as soon as you press the key.
- Fixed: everything you say after Hey Claudio now goes to the Voice Assistant.
  Short commands, such as "Hey Claudio, stop", used to go to the project in
  front as a message, and so did "Hey Claudio" said without a pause after it.
- Fixed: a list to choose from, such as the links in a reply, opens on the
  list. It opened on the OK button, so your screen reader did not read what
  you were being asked.
- Fixed: after a message a minute long, the listen lock no longer plays the
  nothing heard sound for the quiet that follows it.
- Fixed: Default in the Model menu now always means the same model. If your
  Claude Code settings name a model, Default uses it and says so. Before, it
  named your account's default, and switched to that during a conversation,
  while new conversations used the model in your settings.
- Fixed: when you sign in, a browser that opens the sign-in page behind
  other windows is now brought to the front. If the page does not open at
  all within a few seconds, Claudio opens a sign-in page itself, which shows
  a code to paste into Claudio.
- New: the Sign in window says that Claude Code needs a paid Claude plan
  (Pro, Max, Team or Enterprise) or an Anthropic Console account. A free
  Claude account cannot sign in to it. Setup names the plan of the account
  you are signed in with, and says so when it is a free one rather than
  offering to keep it.
- New: the Voice Assistant can answer in a Windows voice or through your
  screen reader, NVDA or JAWS, with nothing to download. It asks which voice
  when you first switch it on, before anything is downloaded, and Back takes
  you to where you were with nothing changed. App settings can remove the
  natural voice's files. Thank you to Laurent, who contributed this work.
- Changed: App settings asks what the assistant speaks with first, the natural
  voice, a Windows voice or your screen reader, and then lists only the voices
  for that, instead of every voice in one long list.
- New: Claudio has its own icon, a speech bubble with sound waves.
- Fixed: pausing Self Drive while it says what it is about to do now stops
  that step. It used to go ahead anyway.
- Fixed: the Voice Assistant's natural voice and the listen lock carry on
  after a problem switching to new headphones or a new microphone. The voice
  could go silent until Claudio was restarted.
- Fixed: choosing Log in or change account says that your account is being
  checked, and choosing it twice no longer opens two sign-in windows.
- Fixed: Try again, after a voice download that failed part way, gives the
  size and progress of what is still to come rather than of the whole
  download.
- Fixed: Play sample, in App settings, works again after you remove the
  natural voice's files. It used to stay silent until you closed App settings.
- Fixed: Escape closes the setup summary when Claudio has to be reopened
  before it can use Claude Code. It used to do nothing.
- Fixed: switching on the Voice Assistant now tells you to start with Hey
  Claudio. Without it, what you say goes to the project you have open.
- Fixed: the user guide's advice on answering an approval by voice no longer
  has part of a sentence missing.
- Fixed: Self Drive stops pressing a key when it can no longer tell where
  focus is and was looking for a particular control. It used to carry on
  pressing without looking.
- Fixed: if Claude stops by itself, Claudio now says so at once and tells you
  how to carry on with the conversation. You used to find out only when your
  next message failed.
- Fixed: one message from Claude Code that Claudio cannot read no longer loses
  the rest of the reply or leaves Claudio saying it is working. Claudio says
  that something may be missing, and carries on.
- Fixed: a mode, model or effort you choose in the first moments of a
  conversation is now used. It used to be refused, or shown as chosen while
  Claude went on with the old one.
- Fixed: when Claude Code refuses a model, the Model menu goes back to the one
  in use.
- Changed: Continue last conversation and Resume a conversation ask first while
  Claude is still working, because they stop its reply.
- Fixed: after you start or open another conversation, nothing from the one
  before is spoken or written in it.
- Fixed: Self Drive stops repeating a key as soon as the window it was working
  in closes or another comes in front. It used to go on pressing, so the rest
  could land in another app. Pausing or stopping the drive now also works part
  way through the repeats.
- Fixed: Self Drive clicks the right button when Windows is set to swap the
  left and right mouse buttons.
- Fixed: Self Drive can read a long document. It used to miss all the text of
  one over about 6,000 characters. It also no longer leaves out repeated
  values next to each other, such as two zeros in a table row, and it can
  reach every control in a window that has more than 300.
- Fixed: a step you pause while Self Drive announces it is no longer announced
  again and then not done.
- Fixed: cancelling a Claudio update as its download ends now always cancels
  it. Pressing F12 again straight after could still let it install.
- Fixed: F12 while Claudio is already checking for an update now tells you the
  result, and an update you answer Later to is not offered again in the same
  session.
- Fixed: the MCP servers window carries on checking a server that is
  connecting after one check fails, so it still tells you when a sign-in is
  finished.
- Fixed: you can swap the voice key and the listen lock key in App settings.
  Claudio used to say that another program was using them.

## Mac, not yet released

Kept for the first Mac release's notes. The Windows build never reads this
section, since its heading is not a version.

- New: Claudio has its own icon, a speech bubble with sound waves, for the
  app and its item in the menu bar, which follows the menu bar's colour.
- New: on a Mac, Command and the key to the left of Z moves to your next
  Claudio window, and with Shift to the one before.
- New: Claudio can update itself on a Mac. Check for Claudio updates
  downloads the new version, closes every Claudio window, puts it in place
  and reopens your window in its conversation.
- Fixed: on a Mac, Self Drive can now choose items in lists, outlines,
  trees, grids and list boxes, open combo boxes and page summaries, move
  sliders, set date pickers, and take over a window opened with Command+N.
  It says when a disclosure is expanded, and knows which of two documents of
  one app is in front.
- Fixed: on a Mac, the User Guide says Return rather than Enter, describes
  setup's permission steps as they are now, and says what Self Drive needs
  Screen Recording for.
- New: On a Mac, App settings has a Permissions tab: a button for each
  permission Claudio uses, saying whether it has it, which explains and asks
  for one it does not. It replaces the two permission buttons on the Voice
  tab.
- New: On a Mac, first-run setup asks for the permissions your features
  need, one at a time, each explained before macOS asks: the microphone,
  System Audio Recording, Documents where needed, then Accessibility and,
  for Self Drive, Screen Recording. Any can be skipped. For one switched on
  in System Settings, setup brings macOS's window in front, puts you on
  Claudio's switch where it can, waits and says when it is on, and closes
  System Settings afterwards. Setup carries on where it was if Claudio is
  quit part-way, and reopens Claudio at the end when a permission needs it.
- Changed: a drive does not start if Self Drive cannot watch your keyboard
  and mouse, since that is how you pause it. On a Mac, allow Claudio under
  Accessibility.
- New: On a Mac, Claudio runs on macOS with VoiceOver: the conversation,
  voice input, the listen lock, the Voice Assistant, the menu bar item and
  Self Drive. The voice key is Control+Shift+Space and the listen lock
  Control+Shift+L, or another key combination; there are no double taps on
  a Mac, where a double tap of Control is macOS's own Dictation shortcut.
- New: On a Mac, Claudio can stop VoiceOver as you start talking, once it
  is allowed under Accessibility. It offers to set this up the first time
  you speak to one of its windows.
- New: On a Mac, Claudio starts each part of a long reply as soon as
  VoiceOver finishes the last, once it is allowed under System Audio
  Recording. It explains this before macOS asks, the first time one of its
  windows is in front with VoiceOver on, and listens to nothing until you
  agree.
- New: On a Mac, a reply is read by VoiceOver in one go, without pauses
  between its parts, unless it is longer than 20,000 characters.
- New: On a Mac, a sent message is not read back to you. "Speak my sent
  messages", on the General tab of App settings, reads it if you want it.
- New: On a Mac, the user guide is a web page VoiceOver can navigate.

## 1.0.0 - 16th December 2026

Claudio 1.0.0 is the first full release. Claudio makes Claude Code much
easier to use. Instead of a terminal, you get an ordinary window: you type in
the message box, and Claude's replies appear in the conversation and are read
aloud as they arrive. It is built to be accessible whether you use a screen
reader, magnification or just the keyboard. You can also speak instead of typing, ask the Voice Assistant
something from anywhere, and let Claude operate other apps for you with Self
Drive.

To get started, press F1 for the User Guide, or choose Claudio tutorial on the
Help menu for a step by step guide.

If you used a beta, this is what changed since the last one.

Voice and the listen lock:

- Start with Hey Claudio, as in "Hey Claudio, what time is it?", to ask the
  Voice Assistant one thing from anywhere, without changing which project you
  are talking to.
- "Talk to" and a project's name, "talk to the assistant" and "which
  project?" work with the voice key as well as the listen lock. From another
  app, the voice key goes to the last project you spoke to, which reads its
  reply to you there; while a project is running a Self Drive, it goes to
  that project.
- Say "repeat" or "latest message" to hear Claude's latest reply again, and
  "previous message" and "next message" to move through its replies.
- In the listen lock, say "mute" and it acts on nothing until you say
  "unmute". While it is talking to a window, that window's message box turns
  red and its status bar says "Listen lock on".
- Turning the listen lock off with its key sends what you said instead of
  dropping it. It says "Listen lock on" straight away through a wired or USB
  microphone, and waits two seconds only for a Bluetooth headset.
- Voice input, the listen lock and the Voice Assistant's voice follow your
  default microphone and speakers as they change, so a headset connected
  later is used straight away.
- A reply that arrives while you are talking waits until you stop, instead
  of being read over you. The Voice Assistant's natural voice is louder and
  steadier.

Self Drive:

- When a step waits for you, a window called Self Drive asks, with Continue,
  Skip, Take over and Stop drive, instead of the old keys. You can leave it to
  look at the app and come back: the step is checked again before it is done.
- Answer a drive by voice: say continue, skip or stop, wait to pause it, or
  "take over" or "no" followed by what to do instead.
- Fields that are yours to fill in, such as a password or a card number, are
  handed to you: Self Drive says "Your turn", puts you in the field, and
  carries on once you leave it. A drive can also end with you left in the
  app.
- Self Drive drives the windows its steps open, sets a slider to a number,
  closes newer Windows 11 apps with Alt+F4, no longer loses characters typing
  into Notepad, and says when it turns to pictures for an app that tells your
  screen reader nothing.

Updates and setup:

- Claudio looks for a new version once as it starts and asks in its own
  window, and after an update it says which version you are on. "Check for
  updates when Claudio starts" is on the General tab of App settings, and F12
  looks at any time.
- Updating or installing over a running Claudio is safe: Setup closes
  Claudio itself, keeps the old version until the new one is in, and stops
  with nothing changed if it cannot.
- Check for Claude Code updates opens a window straight away and says what
  it found, and an update that fails is reported as a failure. Claude Code
  installation report has its own item on the Claude menu.
- Project windows and the Voice Assistant start in Auto permission mode until
  you choose another.

Also:

- Claudio tutorial, on the Help menu, opens Laurent de Fontenay's step by
  step guide in your browser.
- Typing /todos opens the to-do list, and Alt+S saves App settings from every
  tab.
- Smaller fixes: a long message could stretch a window wider than the
  screen, and a message sent while Claude was answering could run with no
  Stop button.

## 1.0.0-beta.15 - 1st December 2026

- Fixed: with Theme set to System in App settings, Claudio stayed light when
  Windows was set to dark mode. It now follows Windows' "Choose your default
  app mode" setting.
- Fixed: after a second copy of Claude Code was uninstalled, a window still
  looked for the removed copy, and a new conversation, or Clear, failed to
  start until Claudio was restarted. It now finds the copy that remains.

## 1.0.0-beta.14 - 24th November 2026

- Fixed: Claudio would not start on a PC without the Microsoft Visual C++
  Redistributable, such as an ARM64 laptop, failing with "DLL load failed
  while importing win32ui". Self Drive's screen pictures no longer need it,
  and taking them no longer leaks Windows drawing resources.
- Changed: the status bar's elapsed time stays blank for the first 30
  seconds of a reply, rather than saying "Under 30 seconds". A short reply
  now leaves the status bar unchanged, so JAWS with Screen Echo on All no
  longer reads it before and after every reply.
- New: App settings' General tab has "Show the status bar". Turned off, the
  status bar is hidden, so a screen reader that reads every change on screen
  has nothing to read, and Status report (Ctrl+Shift+U) still says
  everything it holds.
- Fixed: on App settings' General tab, Alt+P was shared by two checkboxes
  and toggled neither. "Show full path in window title" is Alt+T now.
- Fixed: the user guide said Remote Control needs a Team, Enterprise or
  Max plan. It works on every Claude subscription, Pro included; on Team
  and Enterprise an owner switches it on first.
- Changed: a project window's title no longer carries a number: "Hydra.
  Claudio Project". A window opened anyway on a folder that is already
  open says which window it is, "Hydra, second window", and a window on a
  different folder with the same name as one already open says where it
  is, "App, in Old".
- Changed: App settings has a Listen lock tab and a Voice Assistant tab.
  The Voice tab keeps what both share: speaking into a window, the voice
  key, the microphone timings and speech recognition. On screen, the
  dialog is now sized to its contents instead of filling the height of the
  screen, every tab fits in one row, and no explanation is cut off.
- Fixed: on screen, the status bar's last field (the model) was cut off on
  all but the widest windows. Each field now takes a share of the bar in
  proportion to what it can show.
- Fixed: on screen, a long first line in a dialog, such as Project
  Launcher status, ran past the dialog's edge. It now wraps.
- Fixed: uninstalling Claudio left the background Claudio running, and
  with it the program files it had open. Uninstall now closes every
  running Claudio first.
- Changed: when Claude Code cannot be installed during setup, setup stops
  there instead of carrying on without it. The message says the internet
  connection is the usual cause, Try again checks for Claude Code before
  installing it again, and the Status box holds the installer's error in
  one plain line. Close leaves the Welcome window offering Continue setup.
- Changed: the Claude Code install plays a soft tick-tock while it runs,
  between its "Still installing" announcements. The same clock is a new
  choice for the thinking cue in App settings.
- Fixed: on a fast voice download, the percentages were read out after the
  download had already moved past them. A reading that is out of date is
  now dropped.
- Fixed: Claudio's sound cues were cached in the Windows Temp folder, where
  uninstalling left them. They are now kept with Claudio's other data.
- Changed: when a Claudio update cannot be downloaded, you are told why:
  the connection was lost, the update server stopped answering or is
  having a problem, this PC could not reach it, or the update could not be
  saved. Every failure ends by saying F12 tries again, rather than that
  Claudio will try another day.
- Fixed: a connection lost part way through downloading a Claudio update
  was reported as a download that did not match what Claudio expected,
  the message kept for a damaged or tampered file.

## 1.0.0-beta.13 - 19th November 2026

- Changed: a Claudio window's title starts with what tells it apart, so
  Alt+Tab says it first: the project's folder name, then Remote Control if
  it is on, then "Claudio Project 1". The Assistant and the Project
  Launcher start with their own names.
- Changed: the steps in the to-do list (Ctrl+Shift+D) are numbered.
- Fixed: choosing an item in one of Claudio's lists or dropdowns with Voice
  Access, Self Drive or another tool that selects through UI Automation was
  never noticed: a list's details and buttons stayed on the previous row,
  and a dropdown in App settings did not react to its new choice (playing
  the thinking style, showing the options that go with it). They now
  follow the item chosen, as they do with the arrow keys.
- Fixed: Self Drive could open a dropdown but not close it again, and said
  it was already open. Pressing an open dropdown now closes it.
- Fixed: Self Drive refused a key named in words, such as Ctrl+comma or
  Page Down, and Claude had to try again.

- Changed: the notification area menu offers Project Launcher status in
  place of the launcher's window. It says whether your phone can reach the
  launcher and under what name, lists the projects it was asked to open
  with what became of each, and can copy the session link, show the
  launcher's conversation or turn the launcher off.
- Changed: Claudio's notification area icon says what it is running for,
  such as the Project Launcher or voice input for your open Claudio windows,
  and its menu always offers Open the Assistant. Closing the Assistant with
  the Voice Assistant off closes it for good, as the guide says, rather than
  leaving it on the menu.
- Fixed: Alt+F4 in the Project Launcher's window closed the Assistant as
  well. It now puts the window back in the notification area.
- Fixed: after a Claude Code update, the Project Launcher no longer asks for
  its project list again or puts the session link on the clipboard again.
- Changed: the voice log no longer keeps the words you dictate or the words
  of spoken approvals, only how long they were. A new switch on App
  settings' Troubleshooting tab keeps them, for help with a problem. Voice
  logs written before this change are deleted once.
- Changed: Claudio no longer changes your PowerShell execution policy
  without asking. When it is blocking Claude Code, Claudio asks first.
- Fixed: the update status on App settings' General tab follows the
  interval you choose, rather than saying the old one until you reopen it.
- Fixed: the message stream and focus logs keep only their 20 newest files,
  rather than one more each time a window opens.
- Fixed: JAWS reads the Welcome to Claudio window, the setup summary and the
  sign-in windows as they open, rather than only the focused button. The
  same for the project folder and optional features steps of setup.
- Fixed: installing a Claudio update says it is downloading before the
  progress bar moves, rather than after the bar has already filled.
- Changed: the last thing said before Claudio closes to update says that it
  can take up to a minute and that there is no need to open Claudio yourself.
- Fixed: Skip this version, in the Claudio update offer, did nothing. It now
  closes the offer and the automatic check stops offering that version.
- Changed: the Voice tab's two microphone times now say when each applies:
  sending what you said once you stop talking, and closing the microphone
  when you press the voice key and say nothing.
- Changed: the Voice tab's explanation of the listen lock is shorter and
  says how to talk to another open project.
- Fixed: Self Drive opens only web pages, at an http or https address. Any
  other address, such as one naming a file or a Windows search, could start a
  program without asking.
- Fixed: when another program holds the clipboard after Self Drive pastes
  text, you are told that what you had copied could not be put back, rather
  than it being lost without a word.
- Fixed: the listen lock's notice closes when it has gone unanswered for ten
  minutes, rather than staying up with a Start listening button that did
  nothing.
- Fixed: a Self Drive step under way when you press Stop reports the drive as
  stopped, rather than failing.
- Changed: App settings opens on its tab list, and the sign-in result window
  on Close, ahead of Sign in using a terminal.
- Changed: Enter answers No to starting a new conversation while Claude is
  working, to opening a folder already open in another window, and to
  updating Claude Code while other windows are working.

## 1.0.0-beta.11 - 15th November 2026

- Changed: first-run setup happens in a Welcome to Claudio window, before any
  conversation window opens. It says what setup will do, in numbered steps,
  runs each step in a window of its own, then shows a summary of what was done
  and what was put off, with Start Claudio to open your projects folder.
  Leaving part way carries on from the first step not done at the next
  launch. Claude starts once, signed in and in the folder you chose.
- Changed: installing Claude Code on first run happens in its own window,
  which stays open until it is done, says every 20 seconds that it is still
  working, and offers Try again if it fails. If it still fails, setup carries
  on, and its summary has the command to install it yourself.
- Changed: speaking into a Claudio window is offered in Optional features,
  ticked. Finish downloads what the ticked features need in one window that
  shows its progress, rather than the Voice Assistant downloading in the
  background and talking over the welcome. Switching voice input or the
  Voice Assistant on in App settings uses the same window.
- Fixed: Claudio started from the installer's last page opens in front,
  rather than behind where it had to be found with Alt+Tab.
- Fixed: on a first run, the Voice Assistant never answered. The background
  Claudio now starts only once setup is done and Claude Code is installed.
- Changed: the Voice Assistant is described as answering when a Claudio
  window is not in front, which includes the desktop, rather than from
  another app.
- Added: Download missing voice files, on the Voice tab of App settings,
  fetches the natural voice or speech recognition again after a failed or
  cancelled download.
- Fixed: Claude's natural voice could not be downloaded on a new PC, with a
  certificate error. Claudio's downloads now have Windows check the
  certificate.
- Changed: a code from the sign-in website is pasted into a dialog of its
  own, with OK and Cancel, rather than a box in the sign-in window.
- Fixed: the sign-in window's return to your browser could take you to the
  Alt+Tab switcher instead. It now goes only to your default browser.

## 1.0.0-beta.10 - 10th November 2026

- Added: a middle level for Claude's tool calls. Responses only is now one
  of three levels in App settings, and Ctrl+Shift+F moves through them:
  Responses only, One line for each tool, and Everything. A tool request
  now says what it does, such as "Running: pytest" or "Editing engine.py",
  instead of only the tool's name.
- Added: Allow for this conversation in the approval dialog, so Claude
  stops asking about that tool until the conversation ends. For a command
  it is Use Auto mode for this conversation, as saying "always" does. Both
  routes, the dialog and your voice, share what has been allowed.
- Added: To-do list (Ctrl+Shift+D, or typing /todos) shows Claude's list of
  steps for a longer job and how far through it is. Claude now keeps such a
  list in Claudio, as it does in the terminal.
- Added: Save conversation as text (Ctrl+S) on the Sessions menu.
- Fixed: Alt+D in the approval dialog was both Deny and the details; the
  details are now Alt+T. A PowerShell command's approval now shows the
  command itself, as a Bash one does, rather than its raw settings.

## 1.0.0-beta.9 - 9th November 2026

- Fixed: in the listen lock, something you say while Claude is still
  working is now confirmed by your screen reader, even from another app:
  "Claude is still working. Your message will be sent when it finishes."
  Before, nothing was said, and it could sound as if the lock had not heard
  you.
- Changed: the listen lock's dialog now starts by saying that the
  microphone stays off until you press its Start listening button.
- Fixed: the listen lock can no longer stop hearing you when NVDA is slow
  to respond as you start talking.

## 1.0.0-beta.8 - 9th November 2026

- Fixed: asking Self Drive to open Notepad opens Windows Notepad when
  Notepad++ is installed too, rather than Notepad++.
- Fixed: Self Drive no longer types into an open menu that has nothing
  selected, where each letter would choose a menu item.
- Fixed: ending the listen lock just as it starts no longer leaves the
  microphone open until Claudio is closed.
- Fixed: in the listen lock, NVDA stops at once when you start talking,
  even in the middle of one of the lock's own lines, and a line it could
  not take straight away is no longer said twice.
- Fixed: the first press of the voice key offers the download size of the
  speech recognition model chosen in App settings, rather than always 140
  megabytes.
- New: uninstalling Claudio asks whether to delete its settings, logs and
  downloaded voice models as well. No, the default, keeps them for a
  reinstall. The Claudio Assistant folder is never deleted.
- Fixed: a message sent while Claude is still starting, straight after a
  window opens or a new conversation begins, is no longer lost with an
  error. It waits and is sent as soon as Claude is ready.
- Fixed: when your settings file cannot be read, the copy kept beside it as
  settings.json.unreadable is now always made, rather than sometimes skipped
  while another Claudio window was reading the file.
- Fixed: when signing in to an MCP server cannot open a browser, the sign-in
  address is put on the clipboard and you are told, instead of nothing
  being said.
- Fixed: the Resume a conversation list reads its dates as words, such as
  9th November 2026, rather than as numbers.
- Fixed: several statements in the User guide: /permissions does work when
  typed, a window reopens in its conversation after a Claudio update, the
  elapsed time counts in half minutes, and the Troubleshooting tab's focus
  log is now described.
- New: the User guide has headings. Press H to move to the next section and
  Shift+H to go back, as on a web page; I and L move by list item and list,
  as in the conversation.
- Fixed: the User guide no longer mentions a setting for opening each project
  window on its last conversation, which no longer exists.
- Fixed: App settings is now saved all in one go when you press Save, so a
  problem part way through can no longer leave some of your changes saved
  and the rest lost.
- Fixed: when Claude has run commands since the message you rewind to, the
  rewind confirmation now says that anything those commands changed is not
  undone. Before, it could say Claude had not changed any files, when a
  command had.
- Fixed: a Remote Control conversation no longer stays in the Claude app's
  list on your phone after you close its window, change folder or switch
  Remote Control off. It is archived, as Claude Code's own sessions are.
- Fixed: when Claude Code's settings do not allow the permission mode you
  chose, such as Auto, the welcome now names the mode the conversation is
  really in and says why, instead of naming yours and correcting itself
  afterwards.
- Fixed: an unexpected error anywhere in Claudio is now written to crash.log
  in the logs folder. Before, most errors behind the scenes left no trace at
  all, so a problem you reported could not be tracked down.
- Fixed: if something goes wrong while Claudio reads your account, signs you
  in, loads a conversation, changes an MCP server or checks for and installs
  updates, it now tells you, instead of waiting forever.

## 1.0.0-beta.7 - 7th November 2026

- Removed: "Open each project window on its last conversation" in App
  settings. Reloading a long conversation every time a window opened used
  up your Claude usage whether you wanted it back or not. Continue last
  conversation (Ctrl+Shift+C) brings it back when you ask.
- New: when an MCP server asks you for information partway through a task,
  Claudio shows it as a form you can fill in, or offers to open the web page
  it needs, instead of the request failing. You can submit, decline or
  cancel, and the server is told which.
- Changed: Check for Claude Code updates opens a window with the answer as
  its title. It also holds the installation report, which you can read
  line by line or copy, and Update now installs the update in the same
  window, which then says how it went. The separate installation report
  item on the Claude menu has gone.
- Changed: the listen lock explains itself each time it starts, beginning
  with a warning that it is for headphones or a headset: through speakers,
  Claude hears itself and can keep answering itself. Untick the box in that
  dialog, or "Explain the listen lock each time it starts" on the Voice tab
  of App settings, to go straight to listening.
- Changed: in the listen lock, when it ends, the project you were last
  talking to comes to the front, so it is there when you get back to the
  computer. While the lock is on, focus stays where you left it.
- Fixed: in the listen lock, the assistant's voice and a project's
  permission questions stop your screen reader as they start, instead of
  talking over it.
- Fixed: in the listen lock, a project window you switch away from stops
  reading out its reply, so it no longer talks over what you switched to.
  Its text is still in the chat.
- Fixed: in the listen lock, interrupting Claude while it was reading a long
  reply stopped only the paragraph being read; the rest was read over you.
- Fixed: talking to the assistant, "switch to" and a name that is not an
  open project lists the open projects, instead of being sent to the
  assistant, which could not switch you anywhere.
- Fixed: a cough could be heard as a list of project names and sent to
  Claude.
- Changed: the listen lock ends when the window it is talking to closes,
  instead of staying on with nowhere to send what you say.
- New: while the listen lock is on, a soft tap every 20 seconds when nobody
  is talking, so an open microphone is never forgotten. It can be turned off
  with the other sound cues in Settings.

## 1.0.0-beta.6 - 7th November 2026

- Changed: in the listen lock, a project asks for permission out loud in a
  Windows voice instead of in a dialog nobody across the room can see. Say
  yes, no or always, and talking over the question stops it.
- Fixed: in the listen lock, interrupting Claude about what it was saying
  was often dropped as if it were Claude's own voice heard back.
- Fixed: in the listen lock, "switch to" or "go back to" followed by
  anything that is not an open project, such as "switch to dark mode", is
  sent to Claude instead of being taken as a project name.
- Fixed: in the listen lock, starting to talk again while your last remark
  was still being recognised could let Claude talk over you, and ending the
  lock mid-sentence could leave the Voice Assistant silently dropping its
  replies.

## 1.0.0-beta.5 - 7th November 2026

- New: the listen lock. Hold Shift and double tap Control and the microphone
  stays open, so you can talk to Claude hands free, away from the keyboard.
  Each thing you say is sent when you pause, and talking while Claude speaks
  stops it, screen reader included (headphones needed). It talks to the
  window you started it in, and its replies are read wherever you are. Say
  "talk to the assistant", or "talk to" and an open project, to switch. Say
  "stop listening", or press the voice key, to end it. The key and the
  timings are on the Voice tab of App settings.
- Fixed: when Claude handed work to a subagent on a different model, Claudio
  announced that model as the one in use, then announced the real one again
  at the next reply.
- Changed: Claude's thinking is now headed at level 2 like its replies, so
  2 and Shift+2 in the conversation move through it. 4 is now tool and
  system messages only.
- Changed: Read the status bar in the Claude menu is now called Status
  report, still on Ctrl+Shift+U. MCP servers and Permission rules sit
  in their own group below it.
- Fixed: opening a project from the Projects menu in a window on your
  projects folder no longer ends the conversation there, even while Claude
  is working. Once that window has a conversation, or Remote Control is
  on, the project opens in a new window instead.
- Fixed: in Add MCP server and Add from JSON, your screen reader named each
  field after the one above it, and the first field had no name.
- Fixed: a server you add could be saved but not switched on, with "Server
  not found". Claudio now waits the second or two Claude takes to see it.
- Fixed: Self Drive. What you type on taking over during a pause now
  reaches Claude straight away, instead of the step it was asking about
  going ahead. A paused drive no longer reads on or ends until you choose,
  and typing is refused, with where focus is, when focus is on a button.
  When the window being driven closes, Self Drive says so.
- Fixed: Self Drive no longer waits out its time under a question the app
  had already opened, such as an approval, before the wait began.
- Fixed: Rewind said "undoing them" when Claude had changed one file.
- Fixed: Self Drive could not see a context menu that opens with nothing
  selected, as many do from the Applications key. It now knows when one
  has opened, lists its items, and can choose one.

## 1.0.0-beta.4 - 2nd November 2026

- Added: Self Drive can put you on a paragraph or a heading in a web page,
  using the quick navigation keys every screen reader shares, such as P
  and H.
- Added: with Responses only off, Claude's tool requests and results are
  read aloud as they arrive, a result as its first line and how many lines
  it has, and a soft tap plays for each tool. Speak responses covers the
  speech, and the tap has its own switch on the Audio cues tab.
- Added: Account and usage, a new submenu of the Claude menu, holds Account
  info, Log in or change account and the usage items. Usage summary is
  still Ctrl+U. Usage details shows Claude Code's own usage report, with
  your limits, when they reset and what is using them, and Context details
  shows what is taking up the conversation's context, tool by tool. Each
  opens in a window you can arrow through, and Claude can see it too, so
  you can ask about it.
- Added: MCP servers in the Claude menu (Ctrl+Shift+M) lists the MCP
  servers Claude can use in this conversation, whether each is connected
  and what tools it has. Switch one off for the project to stop Claude
  using it and free the context its tools take up, or reconnect one that
  failed. Add server adds one, a program on this PC or a web address, for
  this project or all your projects, and Claude can use it straight away.
  Remove takes one out of your settings or the project's .mcp.json file.
- Added: Rewind (Ctrl+Shift+Z, on the Sessions menu, which was Undo
  Claude's file changes) now goes back in the conversation too, as the
  terminal's rewind does. Choose one of your messages, then rewind the
  conversation, Claude's file changes, or both. Claude forgets that message
  and everything after it, and the message goes back in the message box for
  you to change and send.
- Added: in MCP servers, Add from JSON adds the servers in a block of JSON
  pasted from a server's instructions, the kind written for Claude Desktop,
  VS Code or Claude Code, and Sign in opens a server's sign-in page in your
  browser, then says when the server has connected.
- Added: Commands on the Help menu (Ctrl+Shift+H, or type /help) lists
  every slash command you can give Claude, your skills and plugins
  included, with what each one does. Type to search it, and Use puts the
  command in your message. For terminal commands that cannot be typed
  here, such as /rewind and /resume, Use opens the menu item that does the
  same job. /reset now starts a new conversation, as /clear does.
- Added: Permission rules in the Claude menu, or type /permissions, lists
  the rules that let Claude use a tool without asking, make it always ask,
  or never allow it, in plain words, with where each rule comes from and
  the settings file a saved one is in.
- Added: "Open each project window on its last conversation" in App
  settings, on the General tab. With it on, a project window reopens the
  most recent conversation in its folder instead of starting a new one.
- Changed: Ctrl+B now sends the command Claude is waiting on to the
  background, as it does in the Claude Code terminal, and sound cues move
  to Ctrl+Shift+Q. Ctrl+Shift+B still sends to the background too.
- Changed: Remote Control now stays on when you start a new conversation,
  resume one or rewind, and the phone carries on in the same place in the
  Claude app. Changing folder still switches it off.
- Fixed: typing /usage or /context no longer announces the model as
  "synthetic", and a resumed conversation shows them as you typed them.
- Fixed: after Claudio updates itself, "Claudio has updated" is the first
  thing you hear when it reopens, ahead of the welcome or your conversation
  loading.
- Fixed: a short answer such as "yes", said straight after the voice tone,
  is heard rather than taken as nothing said.

## 1.0.0-beta.3 - 30th October 2026

- Changed: Remote Control has moved from the Claude menu to the Sessions
  menu, as Remote Control this conversation, since it belongs to the
  conversation, and Ctrl+Shift+R now turns it on and off. Resume a
  conversation no longer has a shortcut key: press Alt, S, R.
- Changed: the remote launcher is now the Project Launcher, on the Tools
  menu, and its App settings tab is now Phone. It appears in the Claude app
  under a new name, Claudio: Project Launcher on, then this PC's name; the
  old remote launcher entry stays in the Code list until the Claude app
  drops it. The launcher starts off after this update, with its model and
  effort back at their defaults, so switch it on again if you use it.
- Changed: one name each. The window on the Projects menu is the Assistant,
  opened with Ctrl+Shift+A, and the switch that has Claude answer aloud from
  other apps is the Voice Assistant, under Tools.
- Changed: Attach a file is now Insert a file, on Ctrl+Shift+I. An error
  inserting one is said at once.
- Changed: Remote Control conversations end with the name of this PC, so
  two PCs on one account are told apart in the Claude app. Set the name on
  the Phone tab of App settings.
- Changed: the Project Launcher uses Claude Haiku, with its own model and
  effort, since it only opens projects.
- Changed: a spoken approval nobody answers is reminded once, then
  cancelled 10 seconds later.
- Changed: the Self Drive pause window says what Claude was about to do,
  and that it looks at the app again when you continue.
- Changed: the Project Launcher says why it is unavailable without a
  projects folder.
- Changed: the onboarding features lead with their names, Voice Assistant
  and Project Launcher.
- Fixed: Self Drive no longer counts a closed Settings, or another closed
  Store app, as an open window. Asking what is on screen with nothing else
  open now says so, rather than describing a blank Settings window.
- Fixed: voice input keeps working when it is the only background feature
  switched on.
- Fixed: the natural voice counts as speaking until its last sentence has
  been heard, so a reminder no longer talks over a question.
- Fixed: Self Drive no longer garbles text typed into Notepad and other
  busy apps, and holding the approval keys down no longer pauses a drive.
- Fixed: Self Drive reads tabs and double spaces as they are, rather than
  as single spaces.
- Fixed: a Self Drive rehearsal gives your window back at its end.
- Fixed: Escape closes the projects folder step of onboarding, and changes
  nothing on the optional features.
- Fixed: moving the projects folder no longer leaves a dead shortcut on a
  OneDrive desktop.
- Fixed: dark mode menus are readable, and Send, Stop and the scroll bars
  follow the theme.
- Fixed: files over 256 KB inserted into a message are read without
  comment.

## 1.0.0-beta.2 - 28th October 2026

- New: ask Claude about Self Drive, such as "what is Self Drive?" or "how
  do I stop a drive?", and it answers from the user guide.
- New: ask for a Self Drive rehearsal in the conversation ("rehearse it
  first"). Every action is announced and none is performed.
- Removed: the Self Drive window and its Tools menu item. Ask for a drive in
  the conversation instead.
- Changed: Show responses only is on unless you turn it off, so a new
  install shows Claude's replies without its tool calls and output.
- Fixed: closing the window, starting a new conversation or resuming
  another now stops any command Claude left running in the background.
- Fixed: in the first step of undoing Claude's file changes, Continue is
  now Alt+O, so it no longer shares Alt+C with Cancel.
- Fixed: text Self Drive pastes into a field is no longer lost when your
  screen reader reads the clipboard at the same moment.
- Fixed: a silent Self Drive under JAWS with the Eloquence voice now waits
  for JAWS to finish speaking before each step.

## 1.0.0-beta.1 - 28th October 2026

- New: Ctrl+Shift+Z undoes the changes Claude made to your files since one
  of your messages. Choose the message and Claudio lists the files and how
  many lines change before anything is undone, with Cancel as the default.
- New: Ctrl+Shift+A attaches files to your message. Search the project by
  name, or browse any other folder. Pictures reach Claude as images.
- New: Ctrl+Shift+T lists Claude's background tasks, with how long each
  has run, its latest output and a way to stop it. Ctrl+Shift+B sends the
  command Claude is waiting on to the background. A task finishing plays a
  sound and is spoken.
- New: with the dark theme, every dialog, the menus, the status bar and
  the Self Drive window are dark too. Every control is still the ordinary
  Windows control, so screen readers read them exactly as before.
- Fixed: dialogs no longer read their first control twice when they open.
- Fixed: with the assistant switched off, the voice key from another app
  no longer reaches its window, and a recording with nothing said is no
  longer sent as a request.
- Fixed: the status bar shows only what Claudio is doing, so NVDA+End
  reads it cleanly.

- New: the conversation is made of ordinary Windows controls instead of an
  embedded web page. It reads the same way in NVDA, JAWS and Narrator, with
  the arrow keys and say-all, and there is no browse mode or focus mode to
  switch between. Tab goes from the conversation to the message box, Send
  and Stop, in the order they are on screen.
- New: single-letter keys in the conversation: H for the next message, 2
  for Claude's next reply, 3 for your next message, 4 for the next thinking,
  tool or system message, I for the next list item and L for the next list.
  Add Shift to go back. They also work from Send and Stop.
- New: Ctrl+F finds text in the conversation, and F3 and Shift+F3 move to
  the next and previous match.
- New: Ctrl+Shift+L lists the links in Claude's reply and opens the one you
  choose. Enter on a link opens it, and Enter on code copies it.
- New: an Advanced screen reader page in App settings, for how the
  conversation is read with JAWS and Narrator.
- Fixed: with JAWS, pressing Tab from the message box after a reply no
  longer reads the end of that reply.
- Fixed: a Claudio window in the background no longer speaks its replies
  over the window in front.
- Claudio no longer needs the Microsoft Edge WebView2 Runtime.

## 1.32.1 - 26th October 2026

- Fixed: with JAWS, pressing Tab from the message box after a reply
  arrived read the end of that reply instead of the Send button. The
  message box now comes before the conversation in the page, while
  staying at the bottom of the window.

## 1.32.0 - 26th October 2026

- New: say "stop", "cancel" or "never mind" on its own and Claude stops
  what it is doing, with a soft falling tone instead of a reply. Before,
  the voice key only silenced the speech, and the answer came back once
  Claude had finished. It works for the assistant and in any Claudio
  window, and a question Claude was waiting on is answered no.
- New: Log focus changes to a file, under Troubleshooting in App settings,
  records where focus goes and what Windows tells your screen reader, to
  help track down a screen reader reading the wrong thing.
- Fixed: with JAWS running, Self Drive no longer talks over JAWS. JAWS is
  now silenced while a drive speaks, as NVDA already was, and both are
  silenced if you run them together.

## 1.31.1 - 25th October 2026

- 1.31.0 was never offered as an update, so its changes reach you in this
  release. Nothing else has changed.
- New: Support this app, on the Help menu, opens the page about supporting
  Claudio's development in your browser.
- New: after Claudio updates itself, the window comes back in the
  conversation you were having, rather than a new one. The update dialog
  says so before you install.
- Fixed: continuing or resuming a conversation froze the whole computer for
  about five seconds, with every key ignored, whichever screen reader you
  use. A conversation of any size now opens in about a second.
- Fixed: the release notes in the update dialog were read twice, the second
  time as half a sentence.
- Fixed: during an update, "Checking the download" was cut off, and the
  warning that Claudio is about to close was not heard at all before the
  installer took over. Each line is now heard in full.

## 1.31.0 - 25th October 2026

- New: Support this app, on the Help menu, opens the page about supporting
  Claudio's development in your browser.
- New: after Claudio updates itself, the window comes back in the
  conversation you were having, rather than a new one. The update dialog
  says so before you install.
- Fixed: continuing or resuming a conversation froze the whole computer for
  about five seconds, with every key ignored, whichever screen reader you
  use. Claudio was waiting for a check on git worktrees that never
  answered. It no longer makes that check, so a conversation of any size
  now opens in about a second.
- Fixed: the release notes in the update dialog were read twice, the second
  time as half a sentence.
- Fixed: during an update, "Checking the download" was cut off, and the
  warning that Claudio is about to close was not heard at all before the
  installer took over. Each line is now heard in full, and the installer
  waits until the warning has been read.
- Changed: once that warning has been read, the update dialog has nothing
  left to press, since nothing more is needed from you.

## 1.30.2 - 25th October 2026

- Fixed: continuing a previous conversation locked the window up while it
  was drawn. A long one was put on screen in a single unbroken go, and
  nothing else could happen until it finished, so the window was frozen and
  silent for several seconds. It is drawn in pieces now, so the window stays
  usable and anything it has to say still gets said.

## 1.30.1 - 25th October 2026

- Fixed: Claudio could not check for its own updates at all. The request
  carried the name Python gives it by default, which the update server
  refuses because unattended scripts use the same one, so every check was
  turned away before it reached the release. Claudio now gives its own name
  and version. No version before this one can ask, so this release has to be
  installed by hand once; every update after it arrives on its own.

## 1.30.0 - 25th October 2026

- New: Ctrl+Shift+U says everything in the status bar in one go: whether
  Claude is ready or working, how long the current reply has been running,
  the permission mode, your usage and the model. It is also in the Claude
  menu, as "Read the status bar".
- Fixed: with NVDA, the status bar key read the menu bar instead of the
  status bar while the Claudio window was maximised. The cause is in the
  toolkit's dark mode rather than in Claudio, so the fix is a work-around: in
  dark mode a maximised window now stops at the edge of the screen instead of
  pushing its border just past it, which is where NVDA looks. Narrator and
  JAWS were never affected.

## 1.29.0 - 25th October 2026

- Changed: installing a Claudio update now happens inside the dialog you
  started it from, instead of handing you back to the conversation. Install
  replaces the question with a progress bar and a button that tells you what
  is happening at each stage: downloading, checking the download, and ready.
  You can cancel while the download runs, and the dialog stays up until the
  installer is running so nothing disappears from under you.
- Fixed: the warning that Claudio is about to close was said after the
  installer had already started, so it was never heard. It now comes first,
  with time to be read.
- Fixed: Claudio comes back to the front after an update instead of reopening
  behind whatever you had turned to, so "Claudio has updated" is heard.
- Fixed: the downloaded installer is now deleted once an update has landed,
  rather than leaving about 90 megabytes behind for every release. A failed
  install still keeps it, so you can run it by hand.
- Fixed: a download that failed could be retried for ever against the same
  address, even after the problem was fixed at the other end. Claudio now
  looks again from scratch.
- Fixed: with Narrator, scan mode turned itself on and off at the Stop button
  while Claude was working, and Tab off that button could appear to go
  nowhere. The button carried a changing elapsed time, rewritten every second,
  which pulled the ground out from under the screen reader. It now reads
  "Claude is working. Press Enter to stop." and does not change while you are
  on it.
- Changed: the status bar is now whether Claude is Ready or Working, how long
  the current reply has been running, the permission mode, your usage, and the
  model. Read it with NVDA+End, Insert+Page Down in JAWS, or the Narrator key
  and backslash in Narrator.
- New: the usage field now includes how full the conversation is, for example
  "context 34%, 5 hour 42%, week 18%". Context is the one you can act on, by
  starting a new conversation. It costs nothing to collect: Claudio asks its
  own copy of Claude Code, which already knows.
- Fixed: changing Show responses only, or starting a new conversation, could
  leave your keyboard on a message that had just been hidden or removed, where
  a screen reader had nothing to report.

## 1.28.0 - 24th October 2026

- New: Claudio keeps itself up to date. Once a day it quietly looks for a
  newer version, and when there is one it writes a line into the conversation
  and says it, without taking your place or interrupting. Pressing F12, or
  choosing Check for Claudio updates on the Help menu, opens a dialog that
  tells you which version
  you are on, which one is on offer, how old it is and what changed, then
  offers Install now, Skip this version, or Later. Nothing is ever installed
  unless you choose it. Installing downloads the installer, checks it is the
  file Claudio was promised, closes every Claudio window and opens this one
  again; a reply in progress stops, but Continue last conversation picks the
  conversation back up. How often Claudio looks, including never, is on the
  General tab of App settings.
- Fixed: with Show responses only turned on, everything Claudio said about
  itself was hidden from the conversation. The welcome, both update checks,
  the project folder confirmations and the plan usage warnings were spoken
  once and then written nowhere you could go back to, and moving to the last
  message landed on nothing. That filter now hides what it says it hides,
  Claude's tool calls and their output, and nothing of Claudio's own.
- Changed: speaking to Claudio is on by default and no longer needs the voice
  assistant. Press the voice key with a Claudio window in front and what you
  say is sent there as if you had typed it, with the reply read by your screen
  reader as usual. You can turn it off on the Voice tab of App settings.
- Changed: the voice assistant is now just the assistant, and is a separate
  switch, off until you turn it on. It answers out loud when no Claudio window
  is in front, so it is there for asking something while you work in another
  app. It is still General chat on the Projects menu, and the Tools menu item
  is now called Assistant.
- Changed: the download is smaller and later. Claude's natural voice, about
  350 megabytes, now comes with the assistant rather than with voice, so
  dictating into windows never fetches it, and onboarding offers 350 megabytes
  instead of 490. Speech recognition, about 140 megabytes, is no longer fetched
  when Claudio starts: the first press of the voice key offers it and waits for
  you to press again, so a key pressed by accident downloads nothing.
- New: the microphone plays a different tone when the assistant is going to
  answer instead of the window you thought was in front, so a wrong window is
  heard at once rather than from the reply.
- New: Claudio says so when you press the voice key with no Claudio window in
  front and the assistant off, instead of recording into silence.
- Changed: the first window you open names the voice key in its welcome, once,
  since there is no longer a switch to turn on that would have mentioned it.
- Fixed: the third-party notices now cover everything voice ships, including
  eSpeak NG and FFmpeg.

## 1.27.3 - 24th October 2026

- Fixed: when Self Drive opened a web page or an app while another window was
  in front, Windows sometimes opened it behind that window, and Self Drive
  reported it as opened with nothing to say it had stayed behind. Anything
  that then worked on the window in front, such as describing what is on
  screen, worked on the wrong one. It now says which window kept the front.
- Fixed: asking Claude to describe what is on screen with no application but
  Claudio open said "no window was found", which sounded like a fault. It now
  says that nothing else is open and offers to open something.

- Fixed: when you approved a step with Control+Windows+Shift+Enter and kept
  the keys held, Self Drive sent its keystrokes while your fingers were still
  on the chord, so the app read them as shortcuts instead. Typed words lost
  all but their last letter, and a key such as Escape did nothing at all. Self
  Drive now waits for the keys to come up, releases them itself if they do
  not, and says so as part of the step.
- Fixed: if a field takes fewer characters than Self Drive typed into it, the
  text is now pasted in instead, and the step reports what the field really
  holds rather than claiming the typing worked.
- Self Drive can now list only the controls you are after when looking at a
  window, which keeps a window holding hundreds of them readable.
- Changed: General chat and the voice assistant are now the same window, the
  Claudio assistant. Ask something out loud and Control+Shift+G opens the
  conversation you have been having, where you can read it, carry on by
  typing, or paste something in. It works in the Claudio Assistant folder in
  your Documents, and the CLAUDE.md file there holds its standing
  instructions. Anything left in general chat's old folder moves across the
  first time. Previous general chat conversations stay where they were and are
  no longer listed.
- Changed: the Projects menu now lists your projects first, with General chat
  and a Project folder actions submenu below them. Typing a project's first
  letter reaches it again: before, the menu's own items claimed letters, and
  pressing F for a project starting with F opened the folder picker instead.

## 1.27.2 - 22nd October 2026

- Fixed: Self Drive can now press Ctrl, Alt, Shift or the Windows key on its
  own, and modifier-only chords such as Alt+Shift. Before, it refused them, so
  a drive could not stop your screen reader speaking with Ctrl or reach an
  app's menu bar with Alt.

## 1.27.1 - 22nd October 2026

- Fixed: turning Bypass permissions on part way through a conversation now
  works. Claude Code would refuse the change, say nothing about it, and the
  next message you sent put the mode back to whatever it had been, which
  sounded like Claudio undoing your choice. Bypass had only ever worked in a
  window that started in it.
- Fixed: when Claude Code refuses a permission mode, for example one your
  settings do not allow, Claudio now says so and names the mode still in
  force, instead of showing a mode the session is not in.

## 1.27.0 - 22nd October 2026

- New: Ctrl+Shift+P turns Bypass permissions on, after the same confirmation
  as the menu, and pressed again goes back to Manual. It is also on the Claude
  menu, under Permission mode, as Toggle Bypass permissions. Ctrl+P still
  never selects it.
- New: a silent drive can let your own keys through without pausing, for a
  demo where you press a key Self Drive cannot, such as one on a keyboard's
  Fn layer. Say you will be pressing keys yourself when you ask for the drive.
  A click still pauses it, and Control+Windows+Shift+Q still stops it.

## 1.26.0 - 21st October 2026

- New: the microphone closes by itself when you stop talking, 3 seconds after
  your last word, or 5 seconds after it opens if you say nothing. Both times
  can be changed on the Voice tab of App settings, where Never leaves closing
  it to the voice key. A recording that reaches two minutes now closes the
  microphone too.
- New: Play sample on the Voice tab, to hear Claude's voice at the chosen
  speed.
- New: all 28 English natural voices are on the Voice tab, each named with
  its accent and whether it is male or female.
- New: when a notification takes the front during a drive, Self Drive brings
  the app back and carries on, unless you pressed a key yourself. Any other
  window in front is still refused, and now named.
- Changed: Self Drive says what a key did to the control it was on, such as
  "is now checked", "is now selected", "now shows 50" or "has the caret at
  the end of its text", where it used to say it could not tell. It also
  names the list, menu or group you arrive in, a grid cell's column and row,
  and a dialog opening or closing, with any status message the page showed
  behind it.
- Changed: a look at an app gives each control's state, such as checked,
  open or selected, and includes the cells of a grid.
- Fixed: the first sentence after the voice assistant started could be spoken
  in the Windows voice instead of the natural one.
- Fixed: Self Drive pressing a key until it reached a control by name stopped
  on any name containing those letters, such as Profile for File.

## 1.25.0 - 21st October 2026

- New: opening a project from the remote launcher that is already open on the
  PC switches remote control on in that window, so you carry on its
  conversation from your phone. It used to refuse.
- New: the remote launcher lists your projects one per line.
- Changed: saying always to the voice assistant's question about a command
  switches that conversation to Auto mode, where Claude Code still stops a
  risky command. It used to mean yes this once, so every command was asked
  about. The next conversation starts in the mode chosen on the Claude menu.
- Changed: the voice assistant reminds you of an unanswered question after 6
  seconds of quiet, counted from when it finishes asking, instead of 12
  seconds from when it started.
- Changed: a silent drive waits up to a minute for your screen reader to
  finish speaking, instead of 15 seconds, so a long announcement is no longer
  cut off.
- Fixed: the voice assistant no longer speaks while you are talking. A
  reminder spoken over your answer was heard as part of it and taken as a no.
- Fixed: a drive started from a conversation now always puts you back in the
  window you asked from. When Claude had opened the app before starting the
  drive, it left you in the app.
- Fixed: a new conversation starts in the permission mode chosen on the Claude
  menu, not one the last conversation moved to by itself.

## 1.24.0 - 20th October 2026

- New: say "new conversation" or "clear" to the voice assistant to start a new
  conversation. After a quiet spell, 30 minutes unless you change it on the
  Voice tab of App settings, your next request starts one by itself.
- New: in a silent drive, each step waits until your screen reader has
  finished speaking, so what it says about the last step is never cut off.
- Changed: the voice assistant decides which tools need your approval from the
  label each connector puts on its tools, not from the tool's name. Tools that
  only look still go ahead without asking.
- Changed: an unattended drive finishes describing each step before doing it
  again. Doing it while it was being described made Self Drive and your screen
  reader talk over each other.
- Changed: the Self Drive paused window is shorter: what paused it, the task,
  and the last and next steps.
- Fixed: the voice assistant's approval questions are no longer lost. The
  first one took several seconds to start, and pressing the voice key to
  answer silenced it before it was heard.
- Fixed: a step sent while a drive is paused now waits for you, instead of
  saying the app is no longer in front.

## 1.23.0 - 20th October 2026

- New: pausing Self Drive by pressing a key now opens a "Self Drive paused"
  window and then stays quiet: no more spoken reminders or ticking while you
  do something else. It says what Claude last did and what it is waiting to
  do, with Continue, Take over and Stop drive buttons. Alt+Tab away and back
  as you need; Escape continues.
- New: Claude no longer changes code in the middle of a drive. It can still
  read logs and files to understand a problem, and makes its fixes once the
  drive is over, so the drive stays short and your machine is not held.
- Changed: in an unattended drive, each step now happens while it is being
  described instead of after, which makes drives noticeably quicker, and
  Claude keeps its step descriptions short.
- Fixed: Self Drive can now press Open, Cancel and similar buttons in older
  Windows dialogs, such as the prompt Windows shows before opening an email
  attachment. Before, the button only received focus.
- Fixed: when a button opens a dialog a moment later, Self Drive now reports
  the dialog. Before, it said nothing had changed.
- Fixed: filling in a field now reports what the field contains, so Claude no
  longer looks again after every field.
- Fixed: when the app being driven is no longer in front, Self Drive now names
  it by its current title.

## 1.22.1 - 19th October 2026

- Fixed: in Self Drive, pressing a button that opens a menu or a dialog is now
  reported as working, with where focus went. Before, it said nothing
  observable had changed.
- Fixed: when Self Drive pastes long text, everything you had copied comes back
  afterwards, images and files included, and the pasted text is kept out of
  your clipboard history. Before, anything but text was lost.
- Fixed: Self Drive's pictures of a window no longer outline controls hidden
  behind a dialog, and now show a dialog the app itself opened.
- Fixed: typing in apps such as Hydra is now reported as arriving, and a paste
  no longer waits 8 seconds before carrying on.
- Fixed: Self Drive can now type characters that need AltGr, such as the euro
  sign, and Ctrl+Plus now zooms.
- Fixed: asking for a second drive while one is running no longer leaves Self
  Drive's keys claimed, which made every later drive fail until Claudio was
  restarted.
- Changed: pressing a button in an app that moves focus to it, such as
  Calculator, is about a second quicker.
- Changed: Self Drive now notices a key that only changes what is drawn, such
  as zooming or selecting text, and lists text editors and web pages among the
  things it can act on.

## 1.22.0 - 19th October 2026

- New: silent Self Drive, for recording demos. Ask for a silent drive in the
  conversation and Self Drive says nothing, plays no sounds and never
  interrupts your screen reader. It still speaks an error, a task it could not
  finish, and its answer to any key you press.
- Fixed: in Self Drive, pressing a button whose name changes when it becomes
  available, or which has moved since Claude last looked, now works first time.
  Before, it was refused, and Claude could announce the same step several
  times over.
- Fixed: in Self Drive, when an app answers a step, Claude is no longer told
  there was no way to tell whether the step worked, and the app's answer is not
  repeated to it twice.
- Fixed: Self Drive could fail with an error when asked to open an app from
  the notification area during a drive.
- Fixed: in Self Drive, when a step is refused, skipped or taken over, or you
  use the keyboard or mouse during a drive, Claude now looks at the window again
  before acting. Before, steps it had already planned could still run against
  a window that had changed, such as a key pressed into a confirmation it
  thought was gone.
- Changed: in Self Drive, pressing continue, skip, take over or repeat cuts off
  what is being said straight away, instead of waiting for the end of the
  sentence.

## 1.21.1 - 18th October 2026

- Fixed: in Self Drive, what an app announces just after a step, such as a
  refresh finishing, now reaches Claude with that step. Before, it arrived a
  step late, so Claude would say it was waiting for something you had already
  heard, and could wait up to a minute for it.
- Changed: the thinking cue starts after 1 second of work instead of 5.

## 1.21.0 - 18th October 2026

- New: a Tools menu, with the Self Drive window, on and off switches for the
  voice assistant and the remote launcher, and App settings, which moves there
  from the Help menu.
- Changed: Open general chat moves from the Claude menu to the Projects menu.
  Ctrl+Shift+G is unchanged.
- Fixed: choosing Silent or Half volume for cues in the background now applies
  to every open Claudio window and to the remote launcher straight away. Before,
  it reached only the window it was changed in, and the remote launcher played
  cues at full volume whatever the setting.

## 1.20.0 - 18th October 2026

- New: the last step of first-run setup offers the remote launcher and the
  voice assistant, so they no longer have to be found in App settings.
- New: setup can put a shortcut to your projects folder on the desktop and
  pin it to Quick access in File Explorer. Both move with the folder if you
  change it later.
- New: Projects menu, Open projects folder in File Explorer.
- New: the voice key can be a double tap of Shift, or a key combination you
  build from Control, Alt, Windows and Shift checkboxes and a key list, on the
  Voice tab of App settings. Save tells you if another program already uses
  the combination.
- New: while remote control is on, the window's title says "Remote control
  on", so you hear it whenever you switch to the window.
- Changed: choosing a projects folder can no longer be skipped. Closing that
  step without choosing asks again the next time Claudio starts. Its buttons
  now say plainly what each does.
- Changed: the project launcher is now called the remote launcher, and its
  App settings tab is now Remote. In the Claude app it appears under Code as
  "Claudio: remote launcher".
- Changed: the voice assistant's starting instructions no longer include an
  email rule. Rules for mail belong to the mail tool you connect.

## 1.19.0 - 17th October 2026

- New: Control+Comma opens App settings.
- Changed: asking Claude to open an app or a web page, or to describe what
  is on your screen, no longer starts a Self Drive. It happens straight away
  and Claude tells you in its reply, without taking your keyboard or
  speaking in Self Drive's voice.
- Changed: when Self Drive presses the same key several times, such as
  arrowing down a list to an item, it says so once and stops as soon as it
  reaches the item, instead of announcing every press.
- New: Self Drive can find and press controls that have no name. Its
  pictures of a window outline each control with its number, so Claude can
  tell what an unlabelled button is and press it.

## 1.18.0 - 17th October 2026

- New: talk to Claude from any app. Turn on the Voice tab of App settings,
  then double tap Control, say what you want, and double tap Control again.
  Claude answers out loud in its own voice while you carry on where you
  are. Speech is recognised on this PC, and the first use downloads what it
  needs. Choose Claude's voice and speed on the same tab, including natural
  voices.
- New: in a Claudio window, what you say is sent to that window as if
  typed.
- New: the voice assistant asks for permission out loud, and you can answer
  by voice or with the Y and N keys.
- New: Self Drive can test an app as well as drive it. Claude can read the
  words an app shows, such as a status line or an error, hear what the app
  announces to your screen reader, wait for something to happen instead of
  checking over and over, and time how long something takes.
- New: Self Drive tells Claude each control's shortcut key, help text and
  which control has focus, names the app each window belongs to, and opens
  an app that is running in the notification area.
- Changed: Self Drive's voice, speed and "Say when waiting for your
  decision" are now on the Self Drive tab of App settings, which also lists
  the keys you answer a drive with. A drive started from a conversation now
  follows "Say when waiting for your decision".
- Changed: updating Claude Code works with other Claudio windows open,
  including the project launcher. They pause while it runs.
- Fixed: turning the message stream log on or off now says so.
- Fixed: a Claudio window running hidden in the background no longer takes
  keyboard focus.
- Fixed: after updating Claudio, the voice assistant and the phone project
  launcher start again straight away, instead of waiting until you next sign
  in to Windows. Opening a Claudio window also starts them if they have
  stopped.
- Fixed: installing an update no longer fails with a message that Setup
  could not close Claudio while the voice assistant or the phone project
  launcher is running. Signing out of Windows and shutting down no longer
  wait on it either.

## 1.17.0 - 17th October 2026

- New: start a project from your phone. Turn on "Start the project launcher
  when you sign in to Windows" on the new Phone tab of App settings. The
  launcher waits in the notification area with remote control on, and is
  listed in the Claude app under Code as "Claudio: project launcher". Ask it
  to open a project and the project opens in its own window on the PC, with
  remote control on, ready to pick up from the phone.
- New: any window can open a project when you ask Claude to, for example
  "open Hydra".
- Fixed: a prompt sent from your phone is no longer hidden when Show
  responses only is on.
- Fixed: when a new conversation, a resume or a folder change switches
  remote control off, Claudio now says so out loud. New conversation also
  warns before it does.
- Fixed: the warning for Don't ask mode said it bypasses safety checks. It
  does the opposite, refusing any tool you have not already allowed, and the
  warning now says so.

## 1.16.1 - 16th October 2026

- Fixed: updating could fail with a program it could not close, often named
  "python". Programs started from a Claudio session were holding one of
  Claudio's own files open. They no longer use Claudio's files at all.
- Fixed: the installer no longer stops responding while it checks whether
  Claudio is running.
- Changed: after an update, Claudio no longer reopens on its own before the
  Finished page. Leave "Launch Claudio" ticked to start it when you press
  Finish.

## 1.16.0 - 16th October 2026

- New: Remote Control is an on and off item in the Claude menu, and the /rc
  command. It shares this window's own conversation with the Claude app on
  your phone or claude.ai/code. A message sent from there appears as "You,
  remotely", and an approval answered there closes the approval box here.
- Changed: permission modes are now Claude Code's own: Manual, Accept edits,
  Plan and Auto. Auto no longer approves everything; Claude still asks before
  risky actions. A mode changed from your phone is announced in the window.
- New: "Still show Claude's thinking" in App settings, on by default. Responses
  only now keeps Claude's thinking in view, because Claude sometimes answers
  you there. With Speak responses on, thinking that is shown is read aloud,
  starting with the word "Thinking".
- Changed: Claude is now asked to put anything meant for you in its reply, not
  only in its thinking.

## 1.15.0 - 12th October 2026

- New: the dark theme now covers the menus, the status bar and every dialog,
  not just the conversation and the title bar. A theme change in App settings
  moves the conversation and title bar at once, and the rest the next time
  Claudio starts.
- Changed: App settings is split into tabs: General, Audio cues, Self Drive and
  Troubleshooting. Control+Tab moves between them. It no longer runs off the
  top of the screen at large display scaling.
- Fixed: Self Drive can now work inside a dialog the app it is driving opens,
  such as a settings window. It used to stop, saying the app was no longer in
  front.
- Changed: during a drive, Self Drive says it is still working in the
  background only after 15 seconds of silence, rather than every time Claude
  reads or runs something between steps.

## 1.14.4 - 11th October 2026

- Fixed: the button that takes you back to the browser while signing in now
  puts focus in the sign-in page, not just the browser window.
- Fixed: when Self Drive brings a window forward from Claudio, it no longer
  sends a stray Alt key press that could move focus to the window's menu.

## 1.14.3 - 11th October 2026

- New: signing in to Claude happens inside Claudio, with no terminal. The Sign
  in window explains what will happen and waits for Continue; your browser then
  opens at the Claude sign-in page, and once you approve, Claudio comes back to
  the front and says which account you are signed in as. While it waits, the
  focused button takes you back to the browser. If the website shows a code, or
  the browser does not open, a button for each shows a box to paste the code
  into. Used in first-run setup and in Log in or change account.
- Changed: the terminal is still there, as "Use a terminal instead". It now
  asks which kind of account you have, so an Anthropic Console account (billed
  by API usage) or a cloud provider can sign in too, and it uses Claude Code's
  screen reader mode.
- Fixed: Account info, and first-run setup's check for whether you are signed
  in, could not read the reply from recent versions of Claude Code.

## 1.14.2 - 11th October 2026

- Fixed: taking over a drive (Control+Windows+Shift+T) now opens the box to
  tell Claude what to do. Before, it closed at once and the drive carried on.
  The box says what Claude was about to do, or that the drive is paused, and
  Enter sends your instruction.
- Fixed: while a drive is paused, Claude no longer talks over you, and the
  reminder about taking over is not read out once you have already done so.
- Fixed: at the end of a drive, your own window is put back in front. Before,
  this usually failed with "I could not put your window back in front".
- Fixed: a click that changes something small, such as closing a dropdown or
  ticking a box, is no longer reported as having changed nothing.
- Fixed: a Store app such as Settings or Calculator no longer reads as empty
  straight after it is brought to the front.

## 1.14.1 - 10th October 2026

- Fixed: a drive started from a conversation now plays the working tick
  while Claude thinks. Before, it was silent.
- New: while driving, Claude says when it is working outside the app, such as
  running a command or looking something up, so a quiet stretch is not
  mistaken for a stall.
- Fixed: Self Drive no longer presses the wrong control when a page changes
  after Claude has read it. It notices, does nothing, and reads the page again.
- Changed: Self Drive no longer says which window it will work in when that
  window is already in front.

## 1.14.0 - 10th October 2026

- New: Effort, in the Claude menu, sets how hard Claude works on each reply,
  from Low (fastest, uses the least of your plan) to Max. Levels the chosen
  model does not offer are unavailable. It changes the running conversation
  straight away, and shows in the status bar beside the model.
- Changed: the Model menu now lists every model Claude Code offers your
  account, by name, so new models appear without a Claudio update. Items
  marked latest move to each new release; the others stay on that version.
- Changed: the model in use is known as soon as Claude starts, instead of
  after its first reply.
- Fixed: choosing Bypass permissions or Don't ask no longer leaves Default
  checked as well in the Permission mode menu.

## 1.13.0 - 10th October 2026

- New: the status bar shows the permission mode and your five hour and weekly
  usage, beside what Claude is doing and the model. The Claudio version moved
  out of the status bar; it is still in Help, About.
- New: Ctrl+P moves to the next permission mode (Default, Accept edits, Plan
  only, Auto) and says it. It never picks Bypass permissions or Don't ask.
- Changed: the Permission mode selector under the message box is gone. Choose
  a mode from the Claude menu, under Permission mode, or with Ctrl+P. Tab now
  moves between the conversation, the message box, Send and Stop.
- Changed: Ctrl+N starts a new conversation, and asks first if the chat has
  anything in it or Claude is still working. Typing /clear does not ask.
- Changed: Ctrl+Shift+N creates a new project. Open folder as project is in
  the Projects menu, with no shortcut.

## 1.12.0 - 10th October 2026

- New: Usage (Ctrl+U) now speaks your figures inside Claudio instead of
  opening a web page. It says how full this conversation's context is, then
  how much of your five hour and weekly limits is used and when each resets.
  The web page is still in the Claude menu as "Open usage page in browser".
- New: Claudio tells you, without being asked, when you are getting close to
  a usage limit and when you reach one.
- New: when a turn ends because of a problem, Claudio says why: the
  conversation is too long, Claude's service is overloaded or limiting
  requests, a server or model error, or a hook stopped it. This is spoken even
  with Speak responses off.
- Improved: updated to the latest Claude Agent SDK, which fixes follow-up
  messages failing after Claude has run background tasks.
- Fixed: pressing Stop before Claude replied said "Done. Nothing to show for
  that." It now says "Stopped."
- Fixed: the build date in Help, About was written in digits, which screen
  readers read out as numbers. It is now written as a date.

## 1.11.0 - 10th October 2026

- New: choose how a drive runs when you do not say. App settings, under
  Conversation, has "When you do not say how, a drive runs as", so if you
  usually want drives unattended you no longer have to say so every time.
  Saying how in your request still wins.
- New: take over now works the same in a drive started from the conversation as
  in the Self Drive window. A box opens asking what Claude should do instead,
  and your answer goes straight to it. Before, Claude was only told you had
  stepped in, and taking over a paused drive did nothing.
- New: the user guide has a Self Drive section covering both ways to start a
  drive, the three modes and every Self Drive key.
- Improved: after each key press, Self Drive now checks where the keyboard
  focus landed in web pages, so Claude knows whether a Tab reached the right
  control or an arrow key was taken by your screen reader.
- Fixed: Self Drive said "No accessibility info found" whenever it took a
  screenshot, even when the app's accessibility info was working fine. It now
  says this only when the app really reports nothing.
- Fixed: choosing from an open dropdown by clicking was refused, because the
  open list counted as another window covering the app.

## 1.10.1 - 4th October 2026

- Fixed: a drive started from a conversation now hands your keyboard back as
  soon as its last step is done, instead of waiting until Claude had finished
  everything else it was doing. Claude's replies after that are read out
  normally rather than in the drive's voice.
- Fixed: with a dropdown open in a web page or browser-based app, Self Drive
  saw the whole page several times over, which buried the dropdown's options.
- Fixed: opening a web address during a drive always failed.

## 1.10.0 - 4th October 2026

- New: Self Drive can run unattended. Say "run it unattended" or "don't ask me
  anything" and it never stops to ask, not even before a step that cannot be
  undone, so a drive left on its own finishes instead of waiting for you. The
  default is unchanged: each step is spoken and only something permanent, like
  overwriting or deleting, waits for your keypress. "Ask me before each step"
  still works too. The Self Drive window offers all three.
- Changed: a drive now opens with just the task and the mode, for example
  "Supervised mode", instead of several sentences of instructions.
- New: a camera shutter sound plays each time Self Drive takes a screenshot,
  in place of a spoken sentence every time. It can be turned off in App
  settings with the other Self Drive sounds.
- Changed: steps no longer end in "Please wait".

## 1.9.0 - 28th September 2026

- New: Self Drive can drag. Some apps have a gesture that is a drag or nothing,
  and until now those could not be driven at all: assigning an action to a
  Stream Deck key, reordering a list, setting a slider that reads as nothing.
  Claude names both ends out loud before it moves anything, because you can see
  neither, and it tells you plainly afterwards that a drag can never report
  whether it worked, so it looks again instead of guessing.
- Fixed: a project window opened from the Projects menu came up without the
  keyboard. It appeared, your screen reader announced it, and nothing you typed
  went anywhere, Tab included.
- Fixed: turning Speak responses off said nothing. From then on every reply
  arrived as a sound with no words, which is hard to tell from the app having
  broken. All three toggles now say which way they have gone, and the off
  direction is spoken whatever the speech setting is.
- Fixed: Claude could tell itself a click had worked when it had no way to
  know, on any window it cannot photograph. It now says so, and looks.
- Fixed: Self Drive could not find apps that came from the Microsoft Store, so
  it could not open Paint or Calculator by name.
- Changed: checking for a Claude Code update promised about a minute and could
  take two, in silence. It now says roughly how long it may take, and tells you
  it is still going every twenty seconds with the count so far.
- Fixed: updating an installation Claudio could not identify refused rather
  than trying. It now asks Claude Code to update itself.

## 1.8.1 - 27th September 2026

- Fixed: Self Drive did not silence NVDA. Every step was announced clearly over
  a screen reader that carried on reading the page underneath it, which is worst
  at the moment a page loads and there is most to say. The file Claudio uses to
  ask NVDA to stop talking was missing from the 1.8.0 installer.
- Fixed: replies were not spoken. With Speak responses turned on, Claudio said
  nothing at all until a Self Drive run had happened, and after one it read every
  later reply in Self Drive's voice instead of your own.
- Fixed: two thinking sounds at once during a Self Drive run, a moment apart.
- Fixed: a Self Drive run started from a conversation now ends when its turn
  ends, instead of staying open and holding on to Claudio's voice.

## 1.8.0 - 27th September 2026

- New: Self Drive. Claude can operate another app or website for you, saying
  out loud what it is about to do and what happened, in a voice of its own so
  you can tell it apart from your screen reader. It is for the app that your
  screen reader cannot read: the settings page with unlabelled buttons, the
  website that needs a mouse, the dialog that reads as an empty window. Claude
  looks at the target with the accessibility tools first and photographs it
  when those come back empty, so an app that tells your screen reader nothing
  can still be described and used.
- There are two ways to start it. Ask in any conversation ("open the RODECaster
  app and mute channel two"), and Claude drives from the conversation you are
  already in, so your own Stop button stops it. Or open the Self Drive window
  from the Claude menu, which keeps the job separate from your project work and
  asks before each step by default.
- Nothing is touched before you have been told what is about to happen. Each
  run starts by reading your task back, naming the app it is going into and
  teaching you the two keys that matter, and only then does it act.
- Pressing any key pauses the run, whatever app is in front. There is nothing
  to remember and no window to find: come back to your machine, touch the
  keyboard, and Claude stops and hands the machine back. Say "carry on" to
  resume, or press the stop keys to end the run. Claude's own keystrokes can
  never trip this, so it will not pause over its own typing.
- Approvals are asked for in the sentence. "Drive it, but check with me before
  each step" is all it takes, and a run started that way puts every action to
  you on a global hotkey that works while the other app is in front. Without
  that, actions that cannot be undone (sending, deleting, paying, posting) are
  still put to you, and everything else is announced as it happens.
- Claude will not report that something worked unless it has seen it work. If
  it cannot tell, it says so, which matters when you cannot look for yourself:
  "the mute is now on" when the mute is off is worse than an honest "I cannot
  tell".
- Self Drive can be turned off completely in App settings, under "Let Claude
  drive apps when you ask it to".

## 1.7.3 - 23rd September 2026

- New: Claude Code installation report, in the Claude menu. It writes into the
  conversation where Claude Code is installed, which version, how it was
  installed, whether an update can be found, and whether there is more than one
  copy on your PC. It also includes what Claude Code says about itself, which
  covers whether its own updater is active and what happened the last time it
  tried to update. It goes into the conversation rather than a pop-up so you can
  read it back and copy it, which is the point: working this out otherwise means
  typing commands into a terminal and copying the output, which is exactly the
  awkward part with a screen reader.
- If Claude Code is installed somewhere Claudio does not recognise, updating now
  says so and names the location it found, instead of quietly running winget
  against a package winget never installed and failing with a message about the
  wrong tool. This can happen when a PC has more than one copy of Claude Code
  and a different one wins.
- Updating Claude Code now happens in a single dialog that stays open until you
  dismiss it. It says what it is doing, then shows the result in a text box you
  can read line by line, with a separate Copy result button so that getting the
  text to the clipboard cannot close the dialog by accident. Previously the
  result appeared in a pop-up that spoke once and vanished, so it was possible
  to update Claude Code, hear only "OK button", and be left with no idea whether
  it had worked or why it had not.
- The dialogs that lead to an update all offer the same pair of buttons now,
  Update now and Not now. Three of them used to word it three different ways,
  which read as three different actions when it is one.
- Claudio no longer says a native install of Claude Code "updates itself in the
  background", which raised the fair question of how, and by what. Claude Code
  checks for its own updates each time it runs, which is while you are using
  Claudio. The dialog says that instead.
- Check for updates now tells you when it could not check, instead of saying
  you are up to date. The check had only two answers where it needed three, so
  a timed out query, a missing winget, and an install method it cannot ask were
  all reported as "Claude is up to date, version X". If it cannot get an
  answer it now says so and offers to install an update anyway.
- Check for updates can no longer be left permanently dead. If an update failed
  part way through, an internal flag stayed set and every later use of the menu
  item did nothing at all, with no message, until the app was restarted.
- If Claude Code was installed with Anthropic's own installer, Check for
  updates no longer replies that you are "normally always on the latest
  version". Claude Code announces its own updates, so that could directly
  contradict what you had just been told. It now offers to install an update
  straight away instead.

Accessibility fixes found in the first test session with JAWS running. All three
were silent on NVDA, which is why they lasted this long.

- Coming back to the conversation from the menu bar or a dialog no longer
  repeats the same name four times over. JAWS announces a chain on re-entering
  the page, and both the page and the conversation area had been given the same
  name, so it said "Chat area" at every step.
- The window no longer introduces itself as "wx web view" on Alt+Tab and at
  startup. It now says "Conversation".
- Confirmed with JAWS that messages are no longer announced as "article", which
  was fixed in 1.7.2 but could not be verified at the time.

## 1.7.2 - 23rd September 2026

- Every message was announced as "article" before it was read. Each message was
  wrapped in an element that carries that role, which JAWS speaks and NVDA
  ignores. The heading inside each message already carries the structure, so
  nothing was lost by removing it.
- Remote control is now described as untested wherever you meet it, rather than
  presented as a finished feature.
- README accuracy pass.

## 1.7.1 - 16th September 2026

- Logging in opens your browser again, instead of asking you to paste a code
  into the terminal window. Claudio was handing Claude Code a console with no
  real input or output attached, so Claude Code decided it was running headless
  and fell back to the paste-a-code login. Affects all three places you can log
  in: first run, Claude menu then Log in or change account, and starting the
  remote control server.

## 1.7.0 - 8th September 2026

- Copy code. Ctrl+Shift+Y, the Sessions menu, or the Copy button under every
  code block. It covers commands written inline in a sentence as well as whole
  blocks, because a one line command is the hardest thing to select by ear. If
  the latest reply has several, a list opens with a preview of each.
- Links in replies now open in your browser. They had never worked, in any
  version, however you activated them.
- Ctrl+Shift+P and Ctrl+Shift+G now work. Both were listed in the menus and the
  user guide while doing nothing at all.
- User guide accuracy pass.

## 1.6.1 - 7th September 2026

- Claudio no longer offers to install Claude Code every time it starts on a
  machine that already has it. Anthropic's installer does not add Claude Code to
  your PATH and does not report that it skipped it, so Claudio could not find a
  perfectly good install. Claudio now repairs the PATH entry itself, once, which
  also fixes typing "claude" in your own terminal.

## 1.6.0 - 20th August 2026

- Dark theme for the conversation, in App settings, following your system
  setting by default. The menu bar cannot be themed and stays light.
- The app is DPI aware, so text and controls are the right size on a scaled
  display instead of half size.
- The window remembers whether you left it maximised, and what size it was.
- Messages Claude sends outside a reply, such as a background task finishing,
  are now headed at level 2 like any other message from Claude. At level 4 they
  could not be found by heading navigation and were not spoken, so a label was
  able to hide a message.
- Replies are labelled correctly after typing ahead, rather than being announced
  as background updates.

## 1.5.2 - 15th August 2026

- A reply to a message you typed while Claude was working is no longer
  mislabelled as a background update, which could leave a real answer unspoken.

## 1.5.1 - 27th July 2026

- Screenshots no longer break the conversation. A large tool result was being
  dropped in silence, which is why nothing appeared in the transcript.
- Typing while Claude is working now reaches Claude within the running turn, the
  same as the terminal. Stop cancels messages typed during that turn, because
  they are part of it.
- Output that arrives when you are not waiting for it is labelled and spoken
  distinctly, so it cannot be mistaken for an answer to your last message.

## 1.5.0 - 25th July 2026

- Works with an npm install of Claude Code. Claudio resolves past npm's wrapper
  script to the real program.
- User guide and About accuracy pass, checked against the menus rather than
  against what they were meant to say.
