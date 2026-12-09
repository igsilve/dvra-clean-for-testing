#!/usr/bin/env bash
set -euo pipefail
# Word-split on newlines and tabs only, so a value containing a space is one
# word even somewhere a pair of quotes was missed.
IFS=$'\n\t'
export PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:/opt/homebrew/bin"
umask 077

readonly LOCK_DIR="/tmp/restaurant-api.lock"
DOCKER="$(command -v docker)" || {
  printf 'docker not found on the pinned PATH\n' >&2
  exit 1
}
readonly DOCKER

# The pin discards the caller's PATH, but a directory on the pinned PATH can
# still be writable - a package manager prefix usually is - so the resolved
# binary is checked rather than assumed. Refuse one that group or others can
# replace.
writable_by_others="$(find "$DOCKER" -maxdepth 0 -perm -go+w 2>/dev/null)" || {
  # Fail closed: a check that could not run is not a check that passed.
  printf 'cannot verify the permissions of %s\n' "$DOCKER" >&2
  exit 1
}
if [ -n "$writable_by_others" ]; then
  printf 'refusing to run %s: writable by group or others\n' "$DOCKER" >&2
  exit 1
fi

readonly COMPOSE_FILE="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)/docker-compose.yml"

# Takes no arguments at all, so there is nothing for a caller to influence.
if [ "$#" -gt 0 ]; then
  printf 'usage: %s\n' "${0##*/}" >&2
  exit 2
fi

# Atomic, so a directory planted by another account on this shared /tmp is
# refused rather than reused. Mode stated rather than left to the umask.
if ! mkdir -m 700 "$LOCK_DIR" 2>/dev/null; then
  printf 'another start/stop is already running\n' >&2
  exit 1
fi
trap 'rmdir "$LOCK_DIR" 2>/dev/null || true' EXIT

# Scoped to this project's compose file, so an unrelated stack on the same
# host is untouched. Orphans go too, or a container from a removed service
# keeps running unsupervised.
"$DOCKER" compose --file "$COMPOSE_FILE" down --remove-orphans --timeout 30

# Confirm rather than assume: `down` can return success while a container is
# still shutting down or wedged.
if "$DOCKER" compose --file "$COMPOSE_FILE" ps --quiet | grep -q .; then
  printf 'containers still running after shutdown\n' >&2
  exit 1
fi
