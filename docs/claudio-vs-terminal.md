# Claudio versus the Claude Code terminal

What changes when you move from the interactive Claude Code terminal (`claude.exe`) to
Claudio, which drives the same engine through the Claude Agent SDK for Python.

Claudio loads the same on-disk configuration as the terminal (user, project and local
settings), so it has real config parity: `CLAUDE.md`, settings, configured MCP servers,
hooks, skills and custom slash commands.

## What works the same

- **SSH, and any other command Claude runs for you.** Claude runs `ssh`, `scp`, `curl` and
  the rest through the Bash tool exactly as it does in the terminal.
- **Custom slash commands** from `.claude/commands`, plus skills, hooks, MCP servers,
  `CLAUDE.md` and permission modes.
- **Interrupting Claude.** The Stop button and Ctrl+. use the SDK interrupt, the same effect
  as pressing Escape in the terminal.
- **Login.** Claudio drives the same `claude.exe` with the credentials already set up on the
  machine, and can sign in itself, inside the app, with a terminal as the fallback.

## Slash commands

- Commands that print their answer work when typed, such as `/compact`, `/usage` and
  `/context`, and the output appears in the conversation. Commands (Help menu,
  Ctrl+Shift+H) lists every one the session accepts, skills and plugins included.
- `/clear`, `/new` and `/reset` are handled by Claudio itself: they start a new
  conversation, the same outcome by a different route.
- `/help`, `/permissions`, `/todos` and `/rc` or `/remote-control` are handled by Claudio
  too, and open its own Commands, Permission rules, To-do list and Remote Control.
- Commands built on the terminal's interactive pickers, such as `/model`, `/config`,
  `/rewind` and `/resume`, cannot be typed. Claudio does each of those jobs from a menu.

## What Claudio does differently

- **Pickers become menus and dialogs.** The model, effort level and permission mode are on
  the Claude menu, Resume a conversation is on the Sessions menu, and Account info, Usage
  details and Context details are under Account and usage on the Claude menu.
- **Checkpoint rewind** (Escape Escape) is Rewind, Ctrl+Shift+Z, on the Sessions menu.
- **@-mentioning a file** is Insert a file, Ctrl+Shift+I: search the project or browse any
  folder, and Claudio adds the @ and the path to your message. A picture is sent to Claude as
  a picture. Pasting an image into the message box is not supported; insert the file
  instead.
- **Remote Control** is a switch on the Sessions menu, Ctrl+Shift+R.
- **Terminal cosmetics**, the verbose toggle, status line and context grid, are gone.
  Claudio has its own equivalents where they matter: how much of Claude's tool use to show
  (Ctrl+Shift+F), the status bar, and Status report (Ctrl+Shift+U).

## SSH in plain terms

SSH is like a phone call between computers: one computer dials another and types commands
down the line. Two situations, and they are not the same.

**Claude makes the call.** You ask Claude to log into a server and restart something, and
Claude runs the SSH command for you. This works exactly the same in Claudio. Nothing is
lost.

**You make the call.** You are sitting at one computer and dialling in to another to use
Claude there. All that travels down the line is text, so only the terminal version of Claude
works at the far end. Claudio is a window with buttons and a chat area, and a window cannot
travel down that line.

Installing Claudio on every computer you physically sit at covers most of this: wherever you
sit, use that machine's app on that machine's files. It does not let you reach machine B
from machine A. For that, SSH across and use terminal Claude, or ask the local Claudio to do
the remote work over SSH for you.

One more catch: Claudio needs a desktop to run on. Headless boxes, a Linux server with no
screen for instance, stay terminal Claude over SSH.

## In short

For day-to-day work on projects that live on the machine in front of you, Claudio loses
almost nothing, and most of what it does lose is terminal UI that was painful with a screen
reader anyway. Keep the terminal around for headless machines, and use Claudio for
everything else.
