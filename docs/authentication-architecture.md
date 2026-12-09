# Authentication architecture and the path to SSO

Recorded for SD Elements T1918 (Integrate with SSO). This control cannot be
implemented inside this repository; it needs provisioning at an identity
provider and an organisational decision about account migration. This document
states where the application stands today and what would have to be true before
the code change is worth making.

## What exists today

Authentication is entirely local:

- `POST /token` takes a username and password, verifies the password against an
  Argon2id hash stored in this service's own `users` table, and issues an HS256
  JWT signed with a secret this service holds.
- Every protected route resolves that token through `get_current_user`, which
  verifies the signature, the pinned algorithm, `exp`, `aud`, `iss` and the
  account's credential generation, then loads the role from the database.

A naming trap worth flagging: the code uses FastAPI's `OAuth2PasswordBearer`
and `OAuth2PasswordRequestForm`. Those are the bearer-token *scheme* helpers.
They do not make this an OAuth2 or OpenID Connect client, and no federation
exists. There is no provider metadata, no discovery document, no JWKS lookup
and no authorization-code flow anywhere in the tree.

## What local authentication leaves this service owning

Because authentication is local, this application — not a central provider —
is responsible for password policy, multi-factor authentication, account
lifecycle including deprovisioning when someone leaves, credential-stuffing
defence, and session revocation. Several of those are only partly addressed
here, and none of them benefit from being solved per application.

## Prerequisites before migrating

Not code work, and all of it belongs to identity and platform owners:

1. **Choose the provider** and register this application as a confidential
   client, with the redirect URIs it will use.
2. **Decide the identity mapping.** The local `users.username` column is the
   subject today. Federated identity should key on the provider's immutable
   subject claim, not on an email or username that can be reassigned.
3. **Plan the migration for existing accounts.** Local password hashes cannot
   be transferred to a provider. Either link accounts on first federated login
   or re-provision users, and decide what happens to accounts with no match.
4. **Agree the token model.** Whether this service continues issuing its own
   short-lived tokens after validating the provider's assertion, or validates
   provider tokens directly on every request via JWKS.

## What the code change then looks like

Once the above is settled, the change is contained: replace the password
verification inside `authenticate_user` with the provider's authorization-code
flow, and extend `get_current_user` to verify provider-issued tokens against
the provider's published keys instead of a local shared secret. The role lookup
and authorization guards stay as they are, because they already read the role
from the database rather than from the token (see T1919).

Until then, the local controls applied under T2, T20, T69, T70, T7353 and
T1919 are what stand in for the provider's guarantees.
