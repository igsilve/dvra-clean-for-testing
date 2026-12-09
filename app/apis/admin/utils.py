"""Disk statistics, read without a shell.

The previous implementation built ``"df -h " + parameters`` and ran it through
``shell=True``, which made the admin role a shell: anything after a ``;`` or
``&&`` in the query string executed as the application user. Rather than
sandboxing that, the subprocess is gone - the standard library reports the same
numbers with no interpreter anywhere in the path, so there is nothing left to
inject into.
"""

import shutil

from audit import audit_log
from fastapi import HTTPException, status

# Mount keys, not paths. The caller names one of these; a path never comes
# from the request, so neither traversal nor a device name can be supplied.
ALLOWED_MOUNTS = {
    "root": "/",
    "data": "/var/lib/app-data",
}

DEFAULT_MOUNT = "root"


def get_disk_usage(mount_key: str = DEFAULT_MOUNT) -> dict:
    """Report usage for one allowlisted mount."""
    try:
        path = ALLOWED_MOUNTS[mount_key]
    except KeyError:
        # The valid keys are not echoed back; knowing which mounts exist is
        # itself information about the host.
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown mount"
        )

    try:
        usage = shutil.disk_usage(path)
    except OSError:
        # The mount path is deliberately absent from the response; it still
        # belongs in the record, or there is no way to tell which mount failed.
        audit_log.exception("disk_usage_failed", extra={"mount": mount_key})
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Disk statistics are unavailable",
        )

    return {
        "mount": mount_key,
        "total_bytes": usage.total,
        "used_bytes": usage.used,
        "free_bytes": usage.free,
    }
