#!/usr/bin/env bash
# Copy this working tree to the Mac and, given a command, run it there from
# the copy's root:
#
#   DevTools/mac_sync.sh
#   DevTools/mac_sync.sh .venv/bin/python -m pytest -q tests/test_peers.py
#
# The copy is the working tree as git sees it (tracked files and untracked
# ones not ignored), so it needs no push. Everything in the copy except its
# .venv is replaced each time, so a file deleted here goes there too.
# MAC_HOST and MAC_DIR override the defaults.
set -euo pipefail

host="${MAC_HOST:-neo}"
dir="${MAC_DIR:-Projects/Claudio}"
root="$(git -C "$(dirname "$0")" rev-parse --show-toplevel)"

git -C "$root" ls-files -z --cached --others --exclude-standard \
  | (cd "$root" && tar --null -T - -cf -) \
  | ssh "$host" "mkdir -p ~/$dir && cd ~/$dir \
      && find . -mindepth 1 -maxdepth 1 ! -name .venv -exec rm -rf {} + \
      && tar -xf -"

if [ "$#" -gt 0 ]; then
  ssh "$host" "cd ~/$dir && $*"
fi
