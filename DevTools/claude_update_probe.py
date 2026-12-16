"""What Check for Claude Code updates relies on: the update lines of
`claude doctor`, the install method Claudio reads from them, and the newest
version on each channel of the server Anthropic's installer reads. Changes
nothing and asks nothing of the model.

    .venv\\Scripts\\python.exe DevTools\\claude_update_probe.py

Measured against Claude Code 2.1.318 (winget) on 9th December 2026: doctor's
"Auto-updates:" line reads "Managed by package manager" for winget, Homebrew
and npm, and otherwise "enabled" or "disabled (<why>)". The channel line reads
"latest" or "stable". The server answers each channel with a bare version
number: 2.1.341 on latest and 2.1.332 on stable that day.
"""

import os
import sys


sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "Project"))

import updater


def main():
    doctor = updater.doctor_summary()
    print("claude doctor:")
    for line in doctor or ["  (nothing read)"]:
        print(f"  {line}")
    print()
    print(f"Install method: {updater.detect_install_method(doctor)}")
    print(f"Auto-updates on: {updater.auto_updates_on(doctor)}")
    print(f"Channel: {updater._update_channel(doctor)}")
    print(f"Installed version: {updater.installed_version()}")
    for channel in ("latest", "stable"):
        print(f"Server's {channel}: {updater._native_latest(channel)}")
    print(f"Update check: {updater.check_for_update()}")


if __name__ == "__main__":
    main()
