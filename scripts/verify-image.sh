#!/usr/bin/env bash
#
# Refuse to run an image this project did not publish.
#
# Used both at the end of the release workflow, so a release cannot publish
# something deployment would reject, and before deploying a published image.
# It fails closed in every direction: a missing cosign, an unresolvable
# digest, an unexpected signer identity or an unexpected issuer are all
# refusals, because "could not check" and "checked and fine" must not produce
# the same exit status.

set -euo pipefail
IFS=$'\n\t'

# A fixed PATH: resolving cosign through an inherited PATH would let whatever
# is earliest on it decide what "verify" means.
PATH="/usr/local/bin:/usr/bin:/bin"
export PATH

usage() {
  printf 'usage: %s <image-repository> <sha256:digest>\n' "${0##*/}" >&2
  exit 2
}

[ "$#" -eq 2 ] || usage

IMAGE="$1"
DIGEST="$2"

# Only ever by digest. A tag can be repointed at a different image between the
# moment it is verified and the moment it is run, which is the whole substance
# of the check.
case "$DIGEST" in
  sha256:*) ;;
  *)
    printf 'refusing to verify %s: not a sha256 digest\n' "$DIGEST" >&2
    exit 1
    ;;
esac

if ! COSIGN="$(command -v cosign)"; then
  printf 'refusing to deploy: cosign is not available to verify %s\n' "$IMAGE" >&2
  exit 1
fi

# Who the signature must belong to. Verifying a signature without pinning the
# identity only establishes that someone signed it, which any attacker with a
# keyless signing account can also do.
: "${COSIGN_IDENTITY_REGEXP:=^https://github\\.com/.+/\\.github/workflows/release\\.yml@refs/tags/v}"
: "${COSIGN_OIDC_ISSUER:=https://token.actions.githubusercontent.com}"

"$COSIGN" verify \
  --certificate-identity-regexp "$COSIGN_IDENTITY_REGEXP" \
  --certificate-oidc-issuer "$COSIGN_OIDC_ISSUER" \
  "${IMAGE}@${DIGEST}" > /dev/null

# The bill of materials has to be signed by the same identity. An image that
# verifies but carries no attested SBOM leaves its contents unaccounted for.
"$COSIGN" verify-attestation \
  --type spdxjson \
  --certificate-identity-regexp "$COSIGN_IDENTITY_REGEXP" \
  --certificate-oidc-issuer "$COSIGN_OIDC_ISSUER" \
  "${IMAGE}@${DIGEST}" > /dev/null

printf 'verified %s@%s\n' "$IMAGE" "$DIGEST"
