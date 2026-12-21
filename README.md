# Claudio

Claudio is an accessible Windows desktop front-end for Claude Code, built for
screen-reader users. (Claude + audio: it can read Claude's replies aloud.)
Instead of driving Claude Code through a terminal, which is noisy and unreliable
with NVDA, JAWS and Narrator, it talks to Claude Code through the official Claude
Agent SDK and presents the conversation as an ordinary window.

## Why this exists

Terminal user interfaces constantly redraw the screen, use spinners and live
regions, and emit colour codes. Screen readers cannot reliably tell what is new,
so the experience is slow and confusing. Claudio removes the terminal from the
loop. You get a normal window: a conversation you can read and navigate by
message, a message box you type into, and true modal dialogs when Claude needs
your approval to run a command or edit a file.

Everything is a native Windows control. The conversation is a read-only text
field, read with the arrow keys and say-all the same way in every screen
reader, with single-letter keys to move between messages. Replies are spoken
through UI Automation notifications as they arrive. There is no browse mode and
focus mode to switch between, and no embedded browser.

## Install

Download the installer from [Claudio's page on the Slight Perception
website](https://slightperception.com/apps/claudio/) and run it. It is a per-user
install, so there is no admin prompt.

You also need **Claude Code** itself, with a paid Claude plan (Pro, Max, Team or
Enterprise) or an Anthropic Console account. A free Claude account cannot sign
in to Claude Code. Claudio does not include Claude Code; it drives the copy on your
machine. On first run, a Welcome to Claudio window installs Claude Code if it
is missing, signs you in, and helps you choose a projects folder. Its last step
offers voice input, the Project Launcher and the Voice Assistant, all described
below.

Requirements: Windows 10 or 11.

A macOS version is being worked on. Its code is in this repository
(`Project/mac/` and the Mac build and dev scripts), but it is unfinished and
not supported, and there is no Mac release. Everything above is about Windows.

## Keyboard

Conversation and message box:

- Enter: send your message
- Shift+Enter: new line inside your message
- Ctrl+E: jump to the message box
- Ctrl+R: jump to Claude's latest reply
- H: next message; 2: Claude's next reply or thinking; 3: your next message;
  4: the next tool or system message (add Shift to go back)
- I: next list item; L: next list (add Shift to go back)
- Enter on a link: open it in your browser; Enter on code: copy it
- Ctrl+F: find in the conversation; F3 and Shift+F3: next and previous match
- Ctrl+.: stop what Claude is doing
- Escape in an approval dialog: deny, which is the safe default

Conversations:

- Ctrl+N: new conversation
- Ctrl+P: next permission mode (Manual, Accept edits, Plan, Auto)
- Ctrl+Shift+P: turn Bypass permissions on after a confirmation, or back to Manual
- Ctrl+Shift+C: continue the last conversation
- Ctrl+Shift+R: turn Remote Control on or off for this conversation
- Ctrl+Shift+I: insert a file into your message: search the project, or browse any folder
- Ctrl+Shift+Y: copy a command or code block from Claude's reply
- Ctrl+Shift+L: open a link from Claude's reply
- Ctrl+Shift+T: list background tasks, read their output or stop one
- Ctrl+Shift+D: Claude's to-do list, and how far through it is
- Ctrl+S: save the conversation as a plain text file
- Ctrl+B: send the command Claude is waiting on to the background
- Ctrl+Shift+Z: rewind the conversation, Claude's file changes, or both, to before one of your messages

Projects and windows:

- Ctrl+Shift+N: create a new project
- Ctrl+Shift+A: open the Assistant, for anything outside a project

Settings and information:

- Ctrl+Shift+Q: sound cues on or off
- Ctrl+Shift+S: speak each reply aloud, on or off
- Ctrl+Shift+F: how much of Claude's tool use to show: responses only, one line for each tool, or everything
- Ctrl+U: hear how full the conversation is and your plan usage
- Ctrl+Shift+U: hear everything the status bar shows
- Ctrl+Shift+M: the MCP servers Claude can use, to switch one off or on
- Ctrl+Comma: App settings
- F1: the user guide
- Ctrl+Shift+H: search the slash commands you can give Claude, and put one in your message
- F12: check for a newer Claudio

Speaking instead of typing, which is on unless you turn it off on the Voice
tab of App settings:

- Double tap Control: start talking. The microphone closes by itself when you
  stop talking, or double tap again to close it sooner. What you say is sent
  to the Claudio window in front as if you had typed it, so the reply comes
  through your screen reader. The Voice tab can change the key to a double
  tap of Shift or a key combination.
- From another app, what you say goes to the last project you spoke to,
  which reads its reply to you there. Say "talk to" and a project's name, or
  "talk to the assistant", to change who you are talking to.
- The first press offers the speech recognition download, about 140 megabytes.
  Nothing is fetched until you press the key again to accept.
- Hold Shift and double tap Control: the listen lock, which keeps the
  microphone open so you can keep talking without pressing a key, until you
  say "stop listening". Say "talk to" and a project's name, or "talk to the
  assistant", to change who you are talking to. It is for headphones or a
  headset: through speakers, Claude hears its own replies and can keep
  answering itself.

The **Voice Assistant**, on the Tools menu and off until you turn it on, lets
you ask the Assistant something from anywhere by starting with Hey
Claudio, as in "Hey Claudio, what time is it?", and it answers out loud, so you
can ask it something without leaving the app you are working in:

- Say "new conversation" to start afresh. It also starts one by itself after a
  quiet spell, 30 minutes unless changed on the Voice Assistant tab.
- It is the same window the Assistant opens in, so Ctrl+Shift+A shows the
  conversation you have been having out loud and lets you carry it on by
  typing.
- It downloads a voice to answer in the first time, about 350 megabytes.

The folder Claude works in is chosen from the **Projects** menu, which can also
open any other folder in its own window, open the **Assistant** for questions
that belong to no project, or show the projects folder in File Explorer. Each window works in one folder. Setup can put a shortcut to the
projects folder on the desktop and pin it to Quick access.

**Remote Control**, on the **Sessions** menu, lets you carry on a window's
conversation from the Claude app on your phone or from claude.ai/code. While
it is on, the window's title says so. The **Project Launcher**, on the **Tools**
menu, waits in the background so your phone can open any project on
this PC.

Claude can also operate another app or website for you with **Self Drive**:
ask in the conversation, for example "open the Rode app and turn the headphone
volume down", and it uses the keyboard and mouse while saying every step out
loud. Ask Claude what Self Drive is for the details. Asking it only to open
an app or a page, or to describe what is on your screen, happens straight away
without a drive.

The model, effort level and permission mode are chosen from the **Claude**
menu. The status bar shows whether Claude is ready or working, how long the
current reply has been running, the permission mode, how full the conversation
is along with your plan usage, and the model. Your screen reader's status bar
command reads it: NVDA+End, Insert+Page Down in JAWS, Narrator key and
backslash in Narrator.

Claudio keeps itself up to date. It looks once as it starts, asks in its own
window when there is a new version, and installs only when you choose to; the
whole download then happens inside one dialog that says what it is doing at
each stage. Whether it looks as it starts is in App settings, and F12 looks
at any time.

## Running from source

Only needed if you are working on Claudio itself; users should install the build.

```
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
DevTools\run-sandbox.bat
```

64-bit Python 3.12 or 3.13: numpy and PyAV need at least 3.12, and Kokoro does not
install on 3.14. `DevTools\run-sandbox.bat` opens the app
on a separate sandbox folder, so a dev window runs alongside an installed copy
instead of fighting it for the same-folder lock. A folder passed as its first
argument is used instead of the default sandbox.

Note that `pip install -r requirements.txt` pulls in the `claude-agent-sdk`
wheel, which carries its own copy of the Claude Code CLI (around 220 MB) inside
the package. The build deliberately excludes it, and the app always uses the
`claude` on your PATH.

## Project layout

- `Project/` the application code
  - `main.py` entry point
  - `engine.py` the asyncio and SDK bridge
  - `ui/main_frame.py` the main window, with its larger pieces beside it:
    `claude_updates.py` (checking for, updating and installing Claude Code),
    `app_updates.py` and `app_update_dialog.py` (Claudio's own update),
    `sign_in.py` (Log in or change account), `model_menus.py`,
    `projects_menu.py`, `remote_control.py`, `history_load.py` and
    `window_chrome.py`
  - `ui/welcome_window.py` first-run setup, before any project window opens,
    with `claude_install.py` and `feature_switches.py` shared with the main
    window
  - `login.py` and `ui/sign_in_dialog.py` signing in to Claude inside the app,
    with no terminal
  - `ui/native_transcript.py` the conversation: the transcript, message box,
    Send and Stop, and the letter keys. `chat/` holds what it draws from: the
    message model, the markdown converter, the RTF it is drawn as and how a
    reply is split for speech. `ui/announce.py` speaks through the screen
    reader
  - `ui/approval_dialog.py` the tool-approval modal
  - `ui/background_host.py` the background Claudio, holding the remote
    launcher, hidden, the Assistant, shown whenever it is asked for, and
    the listener. The first two start at
    Windows sign-in and wait in the notification area (`ui/tray.py`, which
    offers the launcher's status, `ui/launcher_status_dialog.py`); the
    listener instead runs for as long as any Claudio window is open.
    `background.py` holds the switches and `autostart.py` the sign-in entry
  - `project_tools.py` the tools the Project Launcher uses to open a project in
    its own window
  - `remote_names.py` the names the phone's Code list shows, each ending with
    this PC's name
  - `folder_links.py` the desktop shortcut and Quick access pin for the
    projects folder
  - `selfupdate/` Claudio's own update, from the signed index to the download
    and the hand-off to the installer. Not `updater.py`, which is the user's
    Claude Code
  - `voice/` speaking instead of typing: the voice key (`keys.py`) and its
    trigger, the microphone and hearing when you stop talking
    (`endpoint.py`), speech recognition with a local Whisper model, and the
    Voice Assistant's own voice. `ui/voice_listener.py` decides which window
    the words go to, and `ui/voice_turns.py` connects them to the
    Assistant's conversation
  - `win/` and `mac/` each system's half of the code that touches the
    system. The shared module of the same name loads one of them, and the
    Windows build leaves `mac/` out
- `ProjectBuilds/` everything to do with building: `build.bat`, the PyInstaller
  spec and the Inno Setup script, plus the generated output
- `tests/` the pytest suite. Install `requirements-dev.txt`, then run
  `DevTools\run_silent_tests.py`, which runs the suite on a hidden desktop so
  no test can take your keyboard focus. `python -m pytest tests -m desktop`
  runs the tests that open windows and drive them with real keyboard and mouse
  input.
- `DevTools/` the dev launcher, the silent test runner, checks that need a person, a voice or a real Claude
  session, and reproductions for CLI behaviour the engine relies on, including
  `selfdrive_controls.html`, a page of every common control for trying Self Drive
  on. None of it ships.
- `docs/` reference documentation
- `requirements.txt` pinned dependencies; `requirements-dev.txt` adds the test
  runner

## Further reading

[docs/claudio-vs-terminal.md](docs/claudio-vs-terminal.md) sets out what changes
when you move from the Claude Code terminal to Claudio: what works identically,
which slash commands survive the SDK, and what SSH does and does not let you do.

## Licence

Claudio is free software under the **GNU General Public License version 3**. You
are free to use, study, share and modify it. Any version you distribute must
also be free software under the same licence, with its source available. See
[LICENSE](LICENSE).

Everything Claudio uses or ships, and the terms it is under, is listed in
[THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md).

Claudio is an independent project. It is not affiliated with, endorsed by, or
sponsored by Anthropic. "Claude" and "Claude Code" are Anthropic's. Claude Code
itself is not included: Claudio runs the copy you install yourself, as a separate
process.
