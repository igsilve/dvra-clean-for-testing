"""Decode an untrusted image in a process that holds no secrets.

Run as a child process, never imported by the application. Image bytes arrive
on stdin and re-encoded JPEG bytes leave on stdout; a rejection exits non-zero
with a short reason on stderr.

Why a separate process at all (T7412). Pillow is a large C extension parsing
attacker-supplied input, which is the highest-risk third-party component in
this service. Decoding inline in a request worker means a memory-safety flaw
in a format parser executes in a process that holds the database password and
the JWT signing key, and can reach the database over the network. Here it
executes with:

  - no secrets in the environment, because the parent passes a scrubbed one
  - no ability to write files, via RLIMIT_FSIZE 0
  - bounded address space and CPU time, so a decompression bomb or a pathological
    file is killed by the kernel rather than exhausting the host
  - no inherited database session or open socket

This module deliberately imports nothing from the application. Importing
config would pull in settings, which both defeats the point and would fail
outright under the scrubbed environment.
"""

import io
import resource
import sys

ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP"}
MAX_DIMENSION = 4096
MAX_INPUT_BYTES = 2 * 1024 * 1024

# Headroom over the largest legitimate decode (4096x4096 RGB is ~50 MB, and
# convert() holds a second copy) while still bounding a runaway allocation.
ADDRESS_SPACE_LIMIT = 512 * 1024 * 1024
CPU_SECONDS_LIMIT = 10


LIMITS = {
    # No file may be created, whatever the filesystem permissions allow. This
    # is the important one: it denies a code-execution flaw anywhere to write.
    "RLIMIT_FSIZE": (0, 0),
    "RLIMIT_CPU": (CPU_SECONDS_LIMIT, CPU_SECONDS_LIMIT),
    # No child processes, so the decoder cannot spawn anything.
    "RLIMIT_NPROC": (0, 0),
    "RLIMIT_AS": (ADDRESS_SPACE_LIMIT, ADDRESS_SPACE_LIMIT),
}


def apply_limits() -> dict:
    """Bound what this process may consume, before any untrusted byte is read.

    Returns a per-limit report rather than raising. A limit that the platform
    will not accept must not stop the decode, but it must also not vanish
    silently, so the caller can assert on what is actually in force. macOS
    reports an infinite hard RLIMIT_AS and then refuses to set it; Linux, where
    this runs in production, accepts all four. The parent's wall-clock timeout
    is the backstop that does not depend on any of them.
    """
    report = {}
    for name, value in LIMITS.items():
        which = getattr(resource, name, None)
        if which is None:
            report[name] = "unsupported"
            continue
        try:
            resource.setrlimit(which, value)
        except (ValueError, OSError) as exc:
            report[name] = f"refused:{type(exc).__name__}"
        else:
            report[name] = "applied"
    return report


def decode(raw: bytes) -> bytes:
    """Return re-encoded JPEG bytes, or raise ValueError with a reason."""
    from PIL import Image

    # A small file can still describe an enormous bitmap; cap the pixel count
    # Pillow is willing to allocate at all.
    Image.MAX_IMAGE_PIXELS = MAX_DIMENSION * MAX_DIMENSION

    if len(raw) > MAX_INPUT_BYTES:
        raise ValueError("too_large")

    with Image.open(io.BytesIO(raw)) as probe:
        probe.verify()
    with Image.open(io.BytesIO(raw)) as img:
        if img.format not in ALLOWED_FORMATS:
            raise ValueError("unsupported_format")
        if max(img.size) > MAX_DIMENSION:
            raise ValueError("dimensions_too_large")
        out = io.BytesIO()
        # Re-encoded from the decoded pixels, so nothing of the original file
        # structure -- comments, trailing data, an appended script -- survives.
        img.convert("RGB").save(out, format="JPEG", quality=85)
    return out.getvalue()


def main() -> int:
    report = apply_limits()
    if "--report-limits" in sys.argv:
        # Lets the test suite assert which limits are genuinely in force on the
        # platform under test instead of trusting that the call was made.
        import json

        sys.stdout.write(json.dumps(report))
        return 0
    try:
        result = decode(sys.stdin.buffer.read(MAX_INPUT_BYTES + 1))
    except ValueError as exc:
        sys.stderr.write(str(exc))
        return 2
    except Exception as exc:
        # Type only. A decoder's exception text can quote bytes of the input.
        sys.stderr.write(type(exc).__name__)
        return 3
    sys.stdout.buffer.write(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
