# Security requirements for clients of this API

This API is server-side only: there is no JavaScript, TypeScript, HTML template
or single-page-application bundle in this repository, and nothing here writes to
browser storage. The controls below therefore cannot be implemented in this
codebase. They are the responsibility of whichever front-end consumes the API,
and are recorded here so the expectation is explicit rather than assumed.

## Do not persist access tokens in browser storage (SD Elements T1468)

`POST /token` returns a bearer token. Where that token is kept is decided
entirely by the client.

- **Keep it in memory** — a module-scoped variable or in-memory store that dies
  with the tab.
- **Do not** write it to `localStorage`, `sessionStorage`, `IndexedDB`, or a
  cookie without `HttpOnly`. Anything reachable from JavaScript is reachable by
  injected JavaScript, so a single cross-site scripting flaw turns persisted
  tokens into stolen sessions that outlive the page.
- If persistence across reloads is genuinely required, the server should issue a
  refresh credential in an `HttpOnly`, `Secure`, `SameSite=Strict` cookie and
  the access token should stay in memory. That is a server change and is not
  implemented today — raise it rather than working around it client-side.

Encrypting a token before putting it in `localStorage` is **not** a substitute.
The key has to live somewhere the same JavaScript can reach, so the attacker who
can read the ciphertext can read the key.

## Clear personal data on logout (SD Elements T1539)

On logout, discard the in-memory token and any cached profile, order or
address data. Treat a closed session as a reason to drop everything derived
from it, not just the credential.

## Token lifetime and revocation

Access tokens expire 30 minutes after issue, and each carries the account's
credential generation. A password change or a role change increments that
generation and immediately invalidates every token issued beforehand, so clients
must handle a `401` on a previously working token as a normal condition and
re-authenticate rather than retrying.

## Transport (SD Elements T21)

Call the API over HTTPS only. In production the service issues an HSTS header
and redirects plaintext requests, but a client should never be configured with
an `http://` base URL in the first place — production refuses to start with a
cleartext `SERVER_URL`, so the OpenAPI document will never advertise one.

A redirect is not a safety net. The first request has already left the client
by the time the `301` comes back, so a plaintext call to a login or profile
route has put the credential on the wire regardless of what the server answers.

What the client is expected to do:

- **TLS 1.2 at minimum**, 1.3 where available. This is what the service itself
  requires of every peer it calls (`app/tls_policy.py`).
- **Verify the certificate chain and the hostname.** Disabling verification to
  get past a self-signed certificate in a test environment makes the channel
  encrypted but unauthenticated, which stops a passive eavesdropper and not an
  interceptor.
- **Do not pin a cipher list by hand** unless there is a reason to. Platform
  defaults are modern on current runtimes; a hand-written list copied from an
  old guide is the usual way a CBC or static-RSA suite comes back.

### Infrastructure this repository does not control

The reverse proxy or load balancer in front of this service is where the
server-side half of the TLS configuration lives: the certificate, the protocol
floor, the cipher ordering, and the server cipher preference. None of it is in
this repository. The guidance that applies there is the same as above, plus:
no NULL, EXPORT, DES or RC4 suites, no MD5 or SHA-1 as a MAC, ephemeral key
exchange only (ECDHE in preference to DHE), and HTTP-level compression off for
any response carrying a token or session identifier.
