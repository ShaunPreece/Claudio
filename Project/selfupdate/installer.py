"""Running a downloaded update, once it has been checked against the signed
index (`downloader`).

The platform supplies:
  - `file_name(version)`: the installer's name on disk. Named after the
    version, though the one in the bucket is not: the bucket needs a
    permanent link, while a user who has to run one by hand needs to tell
    which is which.
  - `start(installer, restart_arguments, log_path)`: start it, detached, so
    it outlives this process, and see that every Claudio closes for it. The
    window that asked comes back with `restart_arguments`
    (`selfupdate.restart`). What the install did goes to `log_path`.
    Raises OSError when it could not be started.
"""

import sys


if sys.platform == "win32":
    from win.installer import file_name, start
elif sys.platform == "darwin":
    from mac.installer import file_name, start
else:
    raise ImportError(f"No installer for {sys.platform}: the Windows one is "
                      "win/installer.py")
