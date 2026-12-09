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

## Transport

Call the API over HTTPS only. In production the service issues an HSTS header
and redirects plaintext requests, but a client should never be configured with
an `http://` base URL in the first place.
