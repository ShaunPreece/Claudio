"""Fetch, verify, then parse: the whole round trip against a stub server, and
the signature check on its own.

THE SHIPPED PRIVATE KEY IS OFFLINE BY DESIGN, so the happy path can only be
exercised against a key pair these tests generate. That is also why the key is
injectable in the first place.
"""

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from helpers import index_json
from selfupdate import check as checks
from selfupdate import checker, indexfile, signing
from selfupdate.versions import UpdateVersion


class Key:
    def __init__(self):
        self._private = Ed25519PrivateKey.generate()
        self.hex = self._private.public_key().public_bytes(
            Encoding.Raw, PublicFormat.Raw).hex()

    def sign(self, data):
        return self._private.sign(data)


@pytest.fixture
def key():
    return Key()


def server(key, index=None, signature=None, missing=()):
    """A stub `get`: the index at one address, its signature at the other.
    Anything named in `missing` answers None, as a 404 or a dead connection
    does."""
    index = index_json() if index is None else index
    signature = key.sign(index) if signature is None else signature

    def get(url):
        if url.endswith(indexfile.SIGNATURE_FILE_NAME):
            return None if "signature" in missing else signature
        return None if "index" in missing else index

    return get


def run(key, get, running="1.28.0", skipped=None, platform="windows-x64"):
    return checker.run(UpdateVersion.parse(running), skipped, get=get,
                       public_key_hex=key.hex, platform=platform)


# ---- the round trip -------------------------------------------------------

def test_a_signed_index_with_a_newer_version_is_offered(key):
    result = run(key, server(key))
    assert result.verdict == checks.AVAILABLE
    assert str(result.offer.version) == "1.29.0"


def test_the_platform_and_track_in_the_url_follow_the_running_build(key):
    asked = []

    def get(url):
        asked.append(url)
        return server(key)(url)

    run(key, get, running="1.29.0-beta.1", platform="windows-arm64")
    assert asked and all("/claudio/windows-arm64/beta/" in url for url in asked)


def test_a_build_with_no_published_platform_asks_nothing(key):
    asked = []

    def get(url):
        asked.append(url)
        return server(key)(url)

    assert run(key, get, platform=None).verdict == checks.NOT_PUBLISHED
    assert asked == []


def test_an_index_that_does_not_match_its_signature_is_refused(key):
    altered = index_json().replace(b"1.29.0", b"9.99.0")
    get = server(key, index=altered, signature=key.sign(index_json()))
    assert run(key, get).verdict == checks.COULD_NOT_CHECK


def test_an_index_signed_by_another_key_is_refused(key):
    other = Key()
    get = server(key, signature=other.sign(index_json()))
    assert run(key, get).verdict == checks.COULD_NOT_CHECK


@pytest.mark.parametrize("missing", [("index",), ("signature",)])
def test_a_file_that_is_not_there_is_a_silent_failure(key, missing):
    assert run(key, server(key, missing=missing)).verdict \
        == checks.COULD_NOT_CHECK


def test_a_dead_connection_is_a_silent_failure_rather_than_a_raise(
        key, monkeypatch):
    def die(*_args, **_kwargs):
        raise OSError("the connection died")

    monkeypatch.setattr(checker.http.urllib.request, "urlopen", die)
    assert checker.fetch("https://example.com/index.json") is None
    # And through the whole path, with the real fetch in place.
    result = checker.run(UpdateVersion.parse("1.28.0"), None,
                         public_key_hex=key.hex, platform="windows-x64")
    assert result.verdict == checks.COULD_NOT_CHECK


def test_a_signed_index_that_cannot_be_parsed_is_refused(key):
    get = server(key, index=b"{ not json")
    assert run(key, get).verdict == checks.COULD_NOT_CHECK


def test_the_skip_is_honoured_on_the_whole_round_trip(key):
    assert run(key, server(key), skipped="1.29.0").verdict == checks.SKIPPED


# ---- the cap --------------------------------------------------------------

class Endless:
    """A response that never ends, and claims nothing about its length."""

    headers = {}

    def read(self, size=-1):
        return b"a" * (size if size and size > 0 else 1 << 20)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


def test_an_endless_index_is_given_up_on_rather_than_read_whole(monkeypatch):
    # Capped ON THE READ: reading it all and measuring afterwards consumes the
    # whole response into memory before anything notices.
    monkeypatch.setattr(checker.http.urllib.request, "urlopen",
                        lambda *a, **k: Endless())
    assert checker.fetch("https://example.com/index.json") is None


def test_a_declared_length_over_the_cap_is_refused_before_reading(monkeypatch):
    read = []

    class Oversized(Endless):
        headers = {"Content-Length": str(indexfile.MAX_BYTES + 1)}

        def read(self, size=-1):
            read.append(size)
            return b""

    monkeypatch.setattr(checker.http.urllib.request, "urlopen",
                        lambda *a, **k: Oversized())
    assert checker.fetch("https://example.com/index.json") is None
    assert read == []


def test_a_file_exactly_at_the_cap_still_passes(monkeypatch):
    # Refused rather than truncated is the point of the extra byte: a
    # truncated index would fail to verify, reporting a tampering-shaped
    # failure for a file that is merely too big.
    class Exact(Endless):
        def __init__(self):
            self.left = indexfile.MAX_BYTES

        def read(self, size=-1):
            block, self.left = b"a" * self.left, 0
            return block

    monkeypatch.setattr(checker.http.urllib.request, "urlopen",
                        lambda *a, **k: Exact())
    assert len(checker.fetch("https://example.com/index.json")) \
        == indexfile.MAX_BYTES


# ---- the signature on its own ---------------------------------------------

def test_a_genuine_signature_verifies(key):
    data = index_json()
    assert signing.verify(data, key.sign(data), key.hex)


def test_one_changed_byte_is_enough_to_fail_it(key):
    data = index_json()
    assert not signing.verify(data + b" ", key.sign(data), key.hex)


def test_a_tampered_signature_does_not_verify(key):
    data = index_json()
    signature = bytearray(key.sign(data))
    signature[0] ^= 1
    assert not signing.verify(data, bytes(signature), key.hex)


@pytest.mark.parametrize("length", [0, 32, 63, 65, 128])
def test_a_signature_of_the_wrong_length_is_refused(key, length):
    assert not signing.verify(index_json(), b"\x00" * length, key.hex)


@pytest.mark.parametrize("bad", ["", "deadbeef", "z" * 64, "a" * 63, "a" * 65])
def test_a_malformed_key_refuses_everything_rather_than_raising(key, bad):
    # FAILS CLOSED. A key that is not exactly 64 hex characters refuses every
    # signature, which is the only safe way to leave the constant in a public
    # repository.
    data = index_json()
    assert not signing.verify(data, key.sign(data), bad)


def test_the_shipped_key_is_a_real_one():
    assert len(signing.PUBLIC_KEY_HEX) == 64
    bytes.fromhex(signing.PUBLIC_KEY_HEX)


def test_the_request_does_not_go_out_as_a_python_script(monkeypatch):
    """The update server refuses `Python-urllib/<version>`, the name urllib
    sends when it is not given one, because unattended scripts use it. A
    refusal arrives as a 403 that looks exactly like no release existing."""
    sent = []

    class Empty(Endless):
        headers = {}

        def read(self, size=-1):
            return b""

    def capture(request, *_args, **_kwargs):
        sent.append(request.get_header("User-agent"))
        return Empty()

    monkeypatch.setattr(checker.http.urllib.request, "urlopen", capture)
    checker.fetch("https://example.com/index.json")
    assert sent and sent[0] and "urllib" not in sent[0].lower()
    assert sent[0].startswith("Claudio/")
