"""Windows' update installer (`selfupdate.installer`): the Inno Setup
installer, run silently.

CLAUDIO DOES NOT CLOSE ITSELF FOR IT. The installer closes every Claudio, and
opens the one that asked again once the files are in, with the arguments each
/REOPENARG carries (installer.iss, ReopenClaudio).

/VERYSILENT rather than /SILENT: under /SILENT Setup shows a progress window
that takes focus with its Cancel button on it, and JAWS reads nothing from
its bar, so the wait sounds empty and the first Space pressed into it
cancels the install. Claudio has already said it is closing; the next launch
says whether the install took. /SUPPRESSMSGBOXES is deliberately NOT given:
Setup's message boxes still show under /VERYSILENT, and an error the user
can read and answer beats one that is swallowed. /RESTARTAPPLICATIONS is
read by installer.iss, which opens Claudio again only when it is given: a
manual install leaves that to its Finished page, and a silent install has
none. /NORESTART because nothing here justifies rebooting the
machine.
"""

import os
import subprocess

from child_processes import DETACHED


ARGUMENTS = ["/VERYSILENT", "/RESTARTAPPLICATIONS", "/NORESTART"]


def file_name(version):
    return f"Claudio-Setup-{version}.exe"


def start(installer, restart_arguments, log_path):
    reopen = [f"/REOPENARG={argument}" for argument in restart_arguments]
    subprocess.Popen([installer] + ARGUMENTS + reopen + [f"/LOG={log_path}"],
                     cwd=os.path.dirname(installer), close_fds=True,
                     **DETACHED)
