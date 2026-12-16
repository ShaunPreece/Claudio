"""Hands-on check of a Claudio update that goes wrong during the download,
heard through the real update dialog without touching the live bucket.

    .venv\\Scripts\\pythonw.exe DevTools\\selfupdate_failure_check.py --mode drop

Opens a DEV window on the sandbox folder (as run-sandbox.bat does) whose
update server is a small one on this PC. Press F12 for the check: it offers
1.0.0-beta.99, and Install starts a download of a 40 MB stand-in installer,
sent slowly enough for the progress to be heard. Then, by mode:

    drop     the connection closes halfway through the download
    stall    the server goes silent halfway, as a pulled network cable does;
             the download gives up after selfupdate.downloader.TIMEOUT
    corrupt  the whole file arrives but does not match the index's checksum
    server-error  the installer is answered with HTTP 503
    unreachable   the installer's address has nothing listening, as with no
                  internet

Only the transport is replaced: every request for the real update address is
sent to the local server instead, and the index is signed with a key made for
this run, whose public half replaces the app's. The check, the signature, the
index rules, the download and the dialog are the app's own code. Closing the
window ends the process and the server with it.
"""

import argparse
import datetime
import hashlib
import json
import os
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat


sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "Project"))

from selfupdate import check, http, indexfile, signing


OFFERED = "1.0.0-beta.99"
INSTALLER_BYTES = 40 * 1024 * 1024
# About ten seconds for the whole file, so the progress is heard before the
# failure.
SEND_BYTES_PER_SECOND = 4 * 1024 * 1024
CHUNK = 256 * 1024
TRACK = f"/{check.APP}/beta/"
INSTALLER_NAME = "ClaudioSetup.exe"


def build_release(mode):
    """The installer bytes to serve, the signed index and its signature."""
    installer = os.urandom(INSTALLER_BYTES)
    promised = hashlib.sha256(installer).hexdigest()
    if mode == "corrupt":
        installer = bytes([installer[0] ^ 0xFF]) + installer[1:]
    index = json.dumps({
        "version": OFFERED,
        "url": f"{check.ROOT.rstrip('/')}{TRACK}{INSTALLER_NAME}",
        "sha256": promised,
        "notes": f"A test release served from this PC by "
                 f"selfupdate_failure_check, mode {mode}. It cannot install.",
        "released": datetime.date.today().isoformat(),
    }).encode("utf-8")
    key = Ed25519PrivateKey.generate()
    public_hex = key.public_key().public_bytes(
        Encoding.Raw, PublicFormat.Raw).hex()
    return installer, index, key.sign(index), public_hex


def make_handler(mode, installer, index, signature, stop):
    files = {TRACK + indexfile.FILE_NAME: index,
             TRACK + indexfile.SIGNATURE_FILE_NAME: signature}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_GET(self):
            if self.path in files:
                self._send_whole(files[self.path])
            elif self.path == TRACK + INSTALLER_NAME:
                if mode == "server-error":
                    self.send_error(503)
                else:
                    self._send_installer()
            else:
                self.send_error(404)

        def _send_whole(self, body):
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_installer(self):
            self.send_response(200)
            self.send_header("Content-Length", str(len(installer)))
            self.end_headers()
            # The failing modes stop at half, after the full length has been
            # promised, so the client is left short rather than told it ended.
            end = len(installer) // 2 if mode in ("drop", "stall") else len(installer)
            try:
                for start in range(0, end, CHUNK):
                    self.wfile.write(installer[start:min(start + CHUNK, end)])
                    time.sleep(CHUNK / SEND_BYTES_PER_SECOND)
                if mode == "stall":
                    stop.wait()
            except OSError:
                # The app hanging up part way is the failure being checked,
                # not a fault in the server.
                pass
            self.close_connection = True

    return Handler


def route_to(local_root, installer_root=None):
    """Send every request for the real update address to `local_root`, and
    the installer's to `installer_root` where one is given."""
    real_opened = http.opened

    def opened(url, timeout):
        if url.startswith(check.ROOT):
            rest = url[len(check.ROOT):]
            root = (installer_root if installer_root
                    and rest.endswith(INSTALLER_NAME) else local_root)
            url = root + rest
        return real_opened(url, timeout)

    http.opened = opened


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--mode", required=True,
                        choices=("drop", "stall", "corrupt", "server-error",
                                 "unreachable"))
    args = parser.parse_args()
    # Claudio's own main reads its switches from argv.
    sys.argv = sys.argv[:1]

    installer, index, signature, public_hex = build_release(args.mode)
    stop = threading.Event()
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0),
        make_handler(args.mode, installer, index, signature, stop))
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, name="update-test-server",
                     daemon=True).start()

    # Port 1 is reserved and has nothing listening, so connecting is refused.
    route_to(f"http://127.0.0.1:{server.server_address[1]}/",
             "http://127.0.0.1:1/" if args.mode == "unreachable" else None)
    signing.PUBLIC_KEY_HEX = public_hex

    sandbox = os.path.join(os.path.expanduser("~"), "ClaudeSandbox")
    os.makedirs(sandbox, exist_ok=True)
    os.environ["CLAUDE_START_DIR"] = sandbox
    os.environ["CLAUDE_TERM_LABEL"] = "DEV"

    import main as claudio
    try:
        claudio.main()
    finally:
        stop.set()
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
