"""An advisory lock on an open file, which the system drops when the process
holding it ends, so it can never go stale.

Two opens of the same file conflict even inside one process: the background
Claudio holds several windows, and each must be refused a folder another
holds.

The platform supplies:
  - `lock(fh, offset, wait)`: lock the file `fh` at byte `offset`, waiting
    for it when `wait` is true. Raises OSError when it is not taken.
  - `unlock(fh, offset)`: release that lock. Raises OSError.
"""

import sys


if sys.platform == "win32":
    from win.file_locks import lock, unlock
elif sys.platform == "darwin":
    from mac.file_locks import lock, unlock
else:
    raise ImportError(f"No file locks for {sys.platform}: the Windows ones "
                      "are win/file_locks.py")
