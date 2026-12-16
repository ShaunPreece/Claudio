"""The names the Claude app's Code list shows Claudio's windows under. Every PC
signed in to the same account lists its windows together, so each name ends
with the PC it is on: two Project Launchers otherwise appear under one name,
and a message meant for one reaches the other.
"""

import platform

import settings
from system_names import COMPUTER


def windows_name():
    """The computer's name as the system has it, the default for
    `pc_name`."""
    return platform.node() or f"this {COMPUTER}"


def pc_name():
    """The name the user gave this computer in App settings, or the
    system's own."""
    return (settings.PC_NAME.get() or "").strip() or windows_name()


def launcher_name():
    return f"Claudio: Project Launcher on {pc_name()}"


def project_name(folder):
    return f"Claudio: {folder} on {pc_name()}"
