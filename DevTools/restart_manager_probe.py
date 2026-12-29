"""Whether Windows' Restart Manager would agree to close Claudio for an update,
and what it counts as using Claudio.exe. Read only: nothing is closed.

    .venv\\Scripts\\python.exe DevTools\\restart_manager_probe.py [path to an exe]

On an Arm PC with Claudio running, the x64 emulation cache service (XtaCache)
can be listed, and the reason is then "no permission": Restart Manager refuses
to close anything, which is why installer.iss ends and reopens Claudio itself
(CloseRunningClaudio, ReopenClaudio). It comes and goes, so "none" once does not
show that the refusal is gone.

Run it on the PC itself. Over SSH it is in another Windows session, which is a
reason of its own, though XtaCache is still listed.
"""

import ctypes
import ctypes.wintypes as w
import os
import sys


INSTALLED = os.path.join(os.environ["LOCALAPPDATA"], "Programs", "Claudio",
                         "Claudio.exe")
ERROR_MORE_DATA = 234
REASONS = {0: "none", 1: "no permission", 2: "another Windows session",
           4: "a critical process", 8: "a critical service", 16: "itself"}
KINDS = {0: "unknown", 1: "main window", 2: "other window", 3: "service",
         4: "explorer", 5: "console", 1000: "critical"}


class ProcessInfo(ctypes.Structure):
    """RM_PROCESS_INFO."""
    _fields_ = [("pid", w.DWORD), ("started", w.FILETIME),
                ("name", w.WCHAR * 256), ("service", w.WCHAR * 64),
                ("kind", ctypes.c_int), ("status", w.ULONG),
                ("session", w.DWORD), ("restartable", w.BOOL)]


def check(result, call):
    if result != 0:
        raise SystemExit(f"{call} failed: {result}")


def main():
    path = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else INSTALLED
    if not os.path.exists(path):
        raise SystemExit(f"{path} is not there")
    manager = ctypes.WinDLL("rstrtmgr")
    session = w.DWORD()
    key = ctypes.create_unicode_buffer(64)
    check(manager.RmStartSession(ctypes.byref(session), 0, key),
          "RmStartSession")
    try:
        check(manager.RmRegisterResources(
            session, 1, (w.LPCWSTR * 1)(path), 0, None, 0, None),
            "RmRegisterResources")
        room = 0
        while True:
            needed, given = w.UINT(), w.UINT(room)
            found, reason = (ProcessInfo * max(room, 1))(), w.DWORD()
            result = manager.RmGetList(session, ctypes.byref(needed),
                                       ctypes.byref(given), found,
                                       ctypes.byref(reason))
            if result != ERROR_MORE_DATA:
                break
            room = needed.value
        check(result, "RmGetList")
    finally:
        manager.RmEndSession(session)

    print(path)
    print("Reason Restart Manager would refuse: "
          f"{REASONS.get(reason.value, reason.value)}")
    for process in found[:given.value]:
        print(f"  {process.name} {process.service} pid {process.pid}, "
              f"{KINDS.get(process.kind, process.kind)}")
    if not given.value:
        print("  nothing is using it")


if __name__ == "__main__":
    main()
