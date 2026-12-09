"""Transport security policy for outbound connections.

Platform defaults are not a policy: an unset minimum version can still
negotiate TLS 1.0 or 1.1 on an older runtime, and the default cipher list is
broader than this application needs. Both are stated explicitly here so every
outbound call gets the same floor.
"""

import ssl

from requests.adapters import HTTPAdapter

# Ephemeral key exchange only, AEAD ciphers only. The negations are explicit
# rather than implied by the positive list so a future OpenSSL default cannot
# quietly reintroduce them: NULL offers no confidentiality, EXPORT keys are
# breakable by design (FREAK), single DES is brute-forceable, and MD5 and SHA1
# are both broken as MAC and signature primitives.
CIPHER_SUITE = (
    "ECDHE+AESGCM:ECDHE+CHACHA20:DHE+AESGCM:"
    "!aNULL:!eNULL:!NULL:!EXPORT:!DES:!3DES:!RC4:!MD5:!SHA1:!PSK:!SRP"
)


def build_ssl_context(ca_bundle: str | None = None) -> ssl.SSLContext:
    """A context that verifies certificates and refuses legacy protocols."""
    context = ssl.create_default_context(cafile=ca_bundle or None)

    # Certificate and hostname verification stay on: TLS without them is no
    # defence against an active attacker.
    context.check_hostname = True
    context.verify_mode = ssl.CERT_REQUIRED

    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.maximum_version = ssl.TLSVersion.TLSv1_3
    context.set_ciphers(CIPHER_SUITE)

    # Compression over a channel carrying secrets enables CRIME-style
    # recovery of those secrets.
    context.options |= ssl.OP_NO_COMPRESSION

    return context


class TLSPolicyAdapter(HTTPAdapter):
    """Applies ``build_ssl_context`` to every connection in a Session."""

    def __init__(self, *args, ca_bundle: str | None = None, **kwargs):
        self._ca_bundle = ca_bundle
        super().__init__(*args, **kwargs)

    def init_poolmanager(self, *args, **kwargs):
        kwargs["ssl_context"] = build_ssl_context(self._ca_bundle)
        return super().init_poolmanager(*args, **kwargs)

    def proxy_manager_for(self, *args, **kwargs):
        kwargs["ssl_context"] = build_ssl_context(self._ca_bundle)
        return super().proxy_manager_for(*args, **kwargs)
