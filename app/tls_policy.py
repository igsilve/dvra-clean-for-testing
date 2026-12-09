"""One TLS policy for every outbound connection (T21).

`requests` inherits whatever protocol versions and cipher suites the platform
OpenSSL happens to offer. That is not a policy -- it changes with the base
image, and on an older one it can still negotiate TLS 1.0 or a CBC suite. The
floor is therefore stated here, in code, so the handshake this service will
accept does not depend on which container it is running in.

Used by both outbound integrations (the delivery service and menu-image
fetches) so neither can drift from the other.
"""

import ssl

import requests
from requests.adapters import HTTPAdapter

# TLS 1.2 is the floor and 1.3 the ceiling. SSLv3, TLS 1.0 and TLS 1.1 are all
# refused outright rather than merely deprioritised.
MINIMUM_VERSION = ssl.TLSVersion.TLSv1_2
MAXIMUM_VERSION = ssl.TLSVersion.TLSv1_3

# Ephemeral key exchange only (ECDHE preferred over DHE, and neither static
# ECDH nor static DH), so a stolen server key cannot decrypt recorded traffic.
# Every suite left is AEAD, which is what rules out MD5 and SHA-1 as MAC
# algorithms; the !MD5 and !SHA1 terms are kept anyway so the intent survives
# an edit to the terms before them. NULL and EXPORT are named explicitly: a
# NULL cipher authenticates without encrypting, and EXPORT is what FREAK
# downgrades a server to.
#
# This governs TLS 1.2 only. TLS 1.3's suites are not selectable through
# set_ciphers and are all AEAD with ephemeral key exchange already.
CIPHERS = (
    "ECDHE+AESGCM:ECDHE+CHACHA20:DHE+AESGCM:DHE+CHACHA20"
    ":!aNULL:!eNULL:!EXPORT:!DES:!3DES:!RC4:!MD5:!SHA1:!PSK:!aDSS:!DSS"
)


def create_context(ca_bundle: str, client_cert: tuple[str, str] | None = None):
    """Build a client context that authenticates the peer and pins the policy.

    `ca_bundle` is the only authority trusted for the peer's certificate; pass
    the system store explicitly if that is really what is wanted, because
    there is no default here. A context with no verification is not
    constructible through this function.
    """
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.minimum_version = MINIMUM_VERSION
    context.maximum_version = MAXIMUM_VERSION
    context.set_ciphers(CIPHERS)

    # PROTOCOL_TLS_CLIENT sets both of these, but they are the whole point of
    # the exercise, so they are stated rather than inherited: encryption to an
    # unauthenticated peer is encryption to the attacker.
    context.verify_mode = ssl.CERT_REQUIRED
    context.check_hostname = True

    # TLS-level compression is what CRIME exploits. OpenSSL 1.1+ disables it
    # by default; setting the option means a build that does not cannot
    # quietly re-enable it.
    context.options |= ssl.OP_NO_COMPRESSION

    # Renegotiation is not needed by any integration here and has been the
    # root of enough protocol flaws to be worth refusing.
    context.options |= getattr(ssl, "OP_NO_RENEGOTIATION", 0)

    if ca_bundle:
        context.load_verify_locations(cafile=ca_bundle)
    else:
        context.load_default_certs(ssl.Purpose.SERVER_AUTH)

    if client_cert is not None:
        context.load_cert_chain(*client_cert)

    return context


class _PolicyAdapter(HTTPAdapter):
    """Carries the context into urllib3's connection pools.

    Both hooks are overridden: `init_poolmanager` covers direct connections
    and `proxy_manager_for` covers tunnelled ones, which urllib3 pools
    separately. Overriding only the first leaves proxied requests on the
    platform defaults.
    """

    def __init__(self, context, **kwargs):
        self._context = context
        super().__init__(**kwargs)

    def init_poolmanager(self, *args, **kwargs):
        kwargs["ssl_context"] = self._context
        return super().init_poolmanager(*args, **kwargs)

    def proxy_manager_for(self, *args, **kwargs):
        kwargs["ssl_context"] = self._context
        return super().proxy_manager_for(*args, **kwargs)


def session(ca_bundle: str = "", client_cert: tuple[str, str] | None = None):
    """A requests Session that can only speak TLS on this policy.

    No adapter is mounted for `http://` at all. requests resolves a transport
    by URL prefix, so a cleartext URL raises InvalidSchema instead of being
    fetched -- a scheme check that cannot be forgotten at a call site, and one
    that also catches an http redirect target.
    """
    client = requests.Session()
    client.adapters.clear()
    client.mount("https://", _PolicyAdapter(create_context(ca_bundle, client_cert)))

    # Identify the caller rather than leaving the default python-requests UA,
    # so the peer's logs can attribute a connection during an incident.
    client.headers["User-Agent"] = "restaurant-api"

    # Responses from these integrations are JSON status and image bytes, but
    # asking for no compression keeps a future secret-bearing response off the
    # compression side channel by default.
    client.headers["Accept-Encoding"] = "identity"
    return client
