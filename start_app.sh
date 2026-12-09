#!/usr/bin/env bash
set -euo pipefail
# Word-split on newlines and tabs only, so a value containing a space is one
# word even somewhere a pair of quotes was missed.
IFS=$'\n\t'
# Pinned so a directory prepended to PATH by the caller's environment cannot
# supply a different "docker".
export PATH="/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin:/opt/homebrew/bin"
umask 077

readonly LOCK_DIR="/tmp/restaurant-api.lock"
# Resolved through the pinned PATH rather than hardcoded: the pin is what
# stops a substituted binary, and a literal path breaks on a host that
# installs docker somewhere else.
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

# The compose file is addressed by absolute path, so the project acted on is
# this one regardless of the caller's working directory.
readonly COMPOSE_FILE="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)/docker-compose.yml"

# Logical operation keys, not pass-through arguments. A caller cannot name a
# service, point compose at another file, or reach any other subcommand.
usage() {
  printf 'usage: %s [foreground|detached]\n' "${0##*/}" >&2
  exit 2
}

case "${1-foreground}" in
  foreground) readonly MODE_ARGS=() ;;
  detached) readonly MODE_ARGS=(--detach) ;;
  *) usage ;;
esac

if [ "$#" -gt 1 ]; then
  usage
fi

# Mutual exclusion: mkdir is atomic, so only one invocation proceeds and a
# concurrent start and stop cannot interleave into a half-running stack. It
# also means a pre-existing directory is refused rather than reused, so a
# lock planted by another account on this shared /tmp cannot be inherited.
# The mode is stated rather than left to the umask, which a caller sets.
if ! mkdir -m 700 "$LOCK_DIR" 2>/dev/null; then
  printf 'another start/stop is already running\n' >&2
  exit 1
fi
trap 'rmdir "$LOCK_DIR" 2>/dev/null || true' EXIT

"$DOCKER" compose --file "$COMPOSE_FILE" up "${MODE_ARGS[@]}"
