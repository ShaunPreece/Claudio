"""The certificate check for Claudio's own downloads.

PYTHON'S OWN CHECK FAILS ON A NEW WINDOWS INSTALL. `ssl` verifies against the
root certificates already in the Windows store, and Windows fills that store on
demand: a root it has not stored yet is fetched only by Windows' own chain
building, which `ssl` never calls. A download from a server whose root is not
there yet fails with "unable to get local issuer certificate". truststore
hands the whole check to Windows, which fetches the missing root, and also
trusts a company's own root on a network that inspects HTTPS, which a bundled
list such as certifi does not.
"""

import functools
import ssl

import truststore


@functools.cache
def context():
    """The SSL context for every HTTPS request Claudio makes itself. One per
    process: it holds no per-request state."""
    return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
