FROM python:3.12-bookworm@sha256:d1f53c761efb83cc3c238a8ee02e85384c7482f2b282fcbc817e5a38e3d55cd7 AS builder

# The image ships an installer with known archive-handling flaws, so pip is
# patched before it is used to fetch anything. Poetry is pinned to the version
# that produced poetry.lock, so the export cannot silently differ from it.
RUN pip install --no-cache-dir --upgrade "pip==26.3" \
 && pip install --no-cache-dir "poetry==1.6.1"
WORKDIR /app

COPY pyproject.toml poetry.lock ./

# --check first: an export from a lock file that no longer matches the
# manifest would pin whatever the lock happens to hold, which is the drift
# this pinning is meant to remove.
RUN poetry check --lock \
 && poetry export \
      --format requirements.txt \
      --output requirements.txt \
      --only main \
      --no-interaction


FROM python:3.12-slim-bookworm@sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64 AS runtime

# Supplied by the pipeline, so the values describe the build rather than
# whatever the Dockerfile was willing to guess. Deliberately left empty by
# default: a hardcoded revision would be wrong on every build after the first,
# and a wrong origin is worse than a missing one.
ARG VCS_REF=""
ARG BUILD_DATE=""
ARG VERSION=""

# Standard OCI annotations, so `docker inspect` on a running image answers
# which commit produced it without reference to any external record.
LABEL org.opencontainers.image.title="restaurant-api" \
      org.opencontainers.image.description="RESTaurant API - a restaurant ordering and menu management service." \
      org.opencontainers.image.source="https://github.com/dvra/dvra-clean-for-testing" \
      org.opencontainers.image.revision="${VCS_REF}" \
      org.opencontainers.image.created="${BUILD_DATE}" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.base.name="python:3.12-slim-bookworm" \
      org.opencontainers.image.base.digest="sha256:44cf1793efa7c7a476bb0f2cff81443f4a072c90c1cb127e2924933daa3e8c64"

# Only the runtime library is installed; no sudo, no editors, no compiler.
RUN apt-get update \
 && apt-get -y install --no-install-recommends libpq5 \
 && apt-get clean \
 && rm -rf /var/lib/apt/lists/*

COPY --from=builder /app/requirements.txt .

# --require-hashes makes the build verify the contents of every artifact, not
# only its name and version, so a tampered or substituted wheel on the index
# or in a cache fails the build instead of being installed. It also refuses
# any unpinned requirement, so the pinning above cannot be partially bypassed.
RUN pip install --no-cache-dir --upgrade "pip==26.3" \
 && pip install --no-cache-dir --require-hashes -r requirements.txt

COPY app /app
WORKDIR /app

# Application files are owned by root, read-only to the runtime user and
# unreadable to everyone else, so the process cannot rewrite its own code and
# no other account in the image can read it.
RUN useradd --create-home --shell /usr/sbin/nologin app \
 && chown -R root:root /app \
 && chmod -R a-w,o-rwx /app
USER app

# No sudoers rule is created. Nothing in the runtime needs elevated privilege.

# Reaches the app over loopback, which the transport check treats as a secure
# channel; see _is_loopback in app/middlewares.py.
HEALTHCHECK --interval=30s --timeout=3s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8091/healthcheck')"
