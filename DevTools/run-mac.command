#!/bin/bash
# Starts this copy of Claudio on a Mac, as run-sandbox.bat does on Windows.
# Open it from Finder (Terminal runs it, and its window stays behind) or run
# it in a terminal. The copy is what DevTools/mac_sync.sh put here, with the
# virtual environment beside it in .venv. The window title says "dev".
cd "$(dirname "$0")/../Project" || exit 1
CLAUDE_TERM_LABEL=dev exec ../.venv/bin/python main.py
