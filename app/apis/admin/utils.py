import shutil

from fastapi import HTTPException

# Callers select a mount by key; the real paths are defined here, server-side.
# An empty selector means the default mount so the parameterless call still works.
ALLOWED_MOUNTS = {
    "": "/",
    "root": "/",
}


def _format_bytes(num_bytes: int) -> str:
    size = float(num_bytes)
    for unit in ("B", "K", "M", "G", "T"):
        if size < 1024 or unit == "T":
            return f"{size:.1f}{unit}"
        size /= 1024
    return f"{size:.1f}T"


def get_disk_usage(parameters: str = "") -> str:
    """Report disk usage for an allowlisted mount without invoking a shell."""
    try:
        path = ALLOWED_MOUNTS[parameters]
    except KeyError:
        raise HTTPException(status_code=400, detail="Unknown mount")

    usage = shutil.disk_usage(path)
    percent = round(usage.used / usage.total * 100) if usage.total else 0

    header = f"{'Filesystem':<16}{'Size':>8}{'Used':>8}{'Avail':>8}{'Use%':>6}"
    row = (
        f"{path:<16}"
        f"{_format_bytes(usage.total):>8}"
        f"{_format_bytes(usage.used):>8}"
        f"{_format_bytes(usage.free):>8}"
        f"{str(percent) + '%':>6}"
    )
    return f"{header}\n{row}"
