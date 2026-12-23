#!/bin/bash
# Starts a dev window on an isolated sandbox folder, as run-sandbox.bat does on
# Windows, so it runs alongside another Claudio window instead of meeting its
# same-folder lock. Pass a folder as the first argument to use that instead of
# ~/ClaudeSandbox.
#
# CLAUDE_START_DIR is SET here, never inherited: a Claude Code session started
# by Claudio already carries the parent window's project folder in it, which
# would open this window on the very folder the sandbox exists to avoid.
cd "$(dirname "$0")/.." || exit 1
SANDBOX="${1:-$HOME/ClaudeSandbox}"
mkdir -p "$SANDBOX"
cd Project || exit 1
CLAUDE_START_DIR="$SANDBOX" CLAUDE_TERM_LABEL=dev exec ../.venv/bin/python main.py
