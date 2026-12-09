# Pin by digest for reproducible builds, e.g.
#   docker build --build-arg PYTHON_BASE=python:3.12-bookworm@sha256:<digest> .
# Resolve digests with: docker buildx imagetools inspect python:3.12-bookworm
#
# 3.12 rather than 3.10: 3.10 reached end of life in October 2026, and the
# patched releases of pillow, sqlalchemy and python-multipart require >= 3.11.
ARG PYTHON_BASE=python:3.12-bookworm
ARG PYTHON_RUNTIME_BASE=python:3.12-slim-bookworm

FROM ${PYTHON_BASE} AS builder

RUN pip install --no-cache-dir \
      poetry==1.8.5 \
      poetry-plugin-export==1.8.0 \
      pip-audit==2.10.1
WORKDIR /app

COPY pyproject.toml poetry.lock ./

# Fail the build if the lockfile no longer matches the manifest, so a hand-edited
# dependency cannot slip in unresolved.
RUN poetry check --lock

# Two exports from the same lock: the hashed one gates what may be downloaded,
# the plain one installs the wheels we built from it.
RUN poetry export -f requirements.txt --only main -o requirements.txt \
 && poetry export -f requirements.txt --only main --without-hashes \
      -o requirements-nohash.txt

# Audit the resolved runtime set on every build. The two ignored advisories have
# no published fix: both come from python-jose and its mandatory ecdsa
# dependency. Remove an entry as soon as a fix ships -- anything NOT listed here
# fails the build.
RUN pip-audit -r requirements-nohash.txt --no-deps --strict \
      --ignore-vuln PYSEC-2026-4298 \
      --ignore-vuln PYSEC-2026-1325

# Compile wheels in the builder, where a toolchain is available, so the runtime
# stage needs neither gcc nor the -dev headers. --require-hashes means every
# downloaded artifact is verified against the lockfile digest.
RUN apt-get update \
 && apt-get -y install --no-install-recommends gcc libpq-dev \
 && pip wheel --require-hashes --wheel-dir /wheels -r requirements.txt \
 && apt-get clean \
 && rm -rf /var/lib/apt/lists/*


FROM ${PYTHON_RUNTIME_BASE} AS runtime

# Runtime needs only the Postgres client library. No compiler, no editor, no sudo.
RUN apt-get update \
 && apt-get -y install --no-install-recommends libpq5 \
 && apt-get clean \
 && rm -rf /var/lib/apt/lists/*

COPY --from=builder /app/requirements-nohash.txt ./requirements.txt
COPY --from=builder /wheels /wheels
# The requirements file is build input, not something the running service needs;
# leaving it in the image only tells a reader what is installed.
RUN pip install --no-cache-dir --no-index --find-links=/wheels -r requirements.txt \
 && rm -rf /wheels /requirements.txt

COPY app ./app
WORKDIR /app

# Keep the application tree immutable and owned by a different user than the one
# running the process, so the code cannot rewrite itself.
#
# Group, not owner, is how the process gets read access. The obvious spelling
# -- chown root:root with chmod a-w,o-rwx -- yields mode 550/440 on a root:root
# tree, and the "app" user is neither the owner nor in group root, so it would
# land in "other" and be unable to read or even traverse its own code. Owning
# the tree as root:app keeps it unwritable while leaving it readable through
# the group bits, and o= denies everyone else outright.
RUN useradd --create-home --shell /usr/sbin/nologin app \
 && chown -R root:app /app \
 && chmod -R u=rX,g=rX,o= /app

# A read-only root filesystem has nowhere to put bytecode.
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

USER app

HEALTHCHECK --interval=30s --timeout=3s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8091/healthcheck')"
