"""Static file serving limited to a known set of assets.

The application serves a fixed handful of branding images, not arbitrary user
documents. Mounting a directory hands the client control over which path under
it gets opened, so the request is matched against a server-side allowlist
before any file access rather than relying on the directory's contents to stay
harmless.
"""

from pathlib import Path

from starlette.exceptions import HTTPException
from starlette.staticfiles import StaticFiles

# Exact relative paths, not a prefix or a pattern. Adding a file to the
# directory does not make it reachable.
ALLOWED_ASSETS = frozenset({"img/favicon-32x32.png"})

ALLOWED_EXTENSIONS = frozenset({".png"})

# Anchored to this module rather than the working directory: a process started
# from elsewhere would otherwise mount a different tree, and the application
# tree holds the source and the configuration.
STATIC_DIR = (Path(__file__).resolve().parent / "static").resolve()


def static_directory() -> Path:
    """Absolute path to the public asset tree.

    Raises at startup if it is missing, rather than letting every asset
    quietly 404 in production.
    """
    if not STATIC_DIR.is_dir():
        raise RuntimeError(f"static directory missing: {STATIC_DIR}")
    return STATIC_DIR


class AllowlistedStaticFiles(StaticFiles):
    """Serve only the assets named in ``ALLOWED_ASSETS``."""

    def __init__(self, *args, allowed_assets=ALLOWED_ASSETS, **kwargs):
        super().__init__(*args, **kwargs)
        self._allowed_assets = frozenset(allowed_assets)

    def get_path(self, scope) -> str:
        requested = super().get_path(scope)
        # Normalised here so that "img/./favicon-32x32.png" and any traversal
        # attempt are compared in the same form the allowlist is written in.
        normalised = Path(requested).as_posix().lstrip("/")

        if normalised not in self._allowed_assets:
            # A miss is a hard failure. Falling back to the directory lookup
            # would defeat the allowlist entirely.
            raise HTTPException(status_code=404)
        if Path(normalised).suffix.lower() not in ALLOWED_EXTENSIONS:
            raise HTTPException(status_code=404)

        return normalised
