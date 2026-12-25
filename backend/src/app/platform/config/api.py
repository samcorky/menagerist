import os
import shutil
import tempfile
from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field, field_validator

from app.platform.config._base import MenageristBaseSettings
from app.platform.config._types import Origin, ProxyAddress, StarOrCSV  # noqa: TC001 - pydantic resolves these at runtime

CORS_OPEN_HINT = (
    "CORS allows any origin: any website can call this API from a visitor's browser,"
    + " without their cookies. Set MENAGERIST_API_CORS_ORIGINS to the origins"
    + " that need it,"
    + " or leave it empty for same-origin only."
)


class ApiSettings(MenageristBaseSettings, group="api", label="API"):
    """API entrypoint settings."""

    public_origin: Origin | None = Field(
        default=None,
        description=(
            "The address people reach the app at, for example"
            + " https://menagerist.example.com. Other settings default from it;"
            + " each can still be set explicitly."
        ),
    )

    @field_validator("public_origin", mode="before")
    @classmethod
    def _blank_is_unset(cls, value: object) -> object:
        """Treat an empty value (as Compose passes for an unset variable) as unset."""
        return None if value == "" else value

    cors_origins: StarOrCSV[Origin] = Field(
        default=[],
        description="Browser origins; empty means same-origin, '*' means any origin.",
    )

    frontend_dist_path: Path | None = Field(
        default=None,
        description="Built frontend directory; unset in API-only mode.",
    )

    trusted_proxies: StarOrCSV[ProxyAddress] = Field(
        default=["127.0.0.1"],
        description="Trusted proxy IPs/CIDRs (CSV); '*' trusts all peers.",
    )

    metrics_enabled: bool = Field(
        default=False,
        description=(
            "Serve Prometheus metrics at `/api/v1/system/metrics`. Off by default."
            + " Reading them needs a personal access token an administrator gave"
            + " the `system:metrics:read` permission. While off, the address"
            + " answers 404."
        ),
    )

    metrics_dir: Path | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "MENAGERIST_API_METRICS_DIR", "PROMETHEUS_MULTIPROC_DIR"
        ),
        description=(
            "Where the web workers share their request counts while metrics are"
            + " on. The Prometheus client's files in it are removed each time the"
            + " server starts. Unset uses a new `menagerist-metrics-` directory in"
            + " the system temporary directory,"
            + " removed when the server stops; set it for a read-only container"
            + " filesystem, to a writable or memory-backed mount."
        ),
    )


@lru_cache(maxsize=1)
def get_api_settings() -> ApiSettings:
    """Return the cached API settings."""
    return ApiSettings()


def prepare_metrics_directory() -> Path | None:
    """Make the directory the web workers share request counts in, ready to use.

    Returns `None` while metrics are off. Otherwise the directory holds none of the
    Prometheus client's files from an earlier run, as the client requires, and its
    path is put where the client reads it, so every worker the server starts
    afterwards inherits it. A directory made here is the caller's to remove with
    `remove_metrics_directory`.
    """
    settings = get_api_settings()
    if not settings.metrics_enabled:
        return None
    directory = settings.metrics_dir
    if directory is None:
        directory = Path(tempfile.mkdtemp(prefix="menagerist-metrics-"))
    else:
        directory.mkdir(parents=True, exist_ok=True)
        # Only the client's own files: the directory may be a mount shared with others.
        for stale in directory.glob("*.db"):
            stale.unlink(missing_ok=True)
    os.environ["PROMETHEUS_MULTIPROC_DIR"] = str(directory)
    return directory


def remove_metrics_directory(directory: Path | None) -> None:
    """Remove a directory made by `prepare_metrics_directory` when the server stops."""
    if directory is not None and get_api_settings().metrics_dir is None:
        shutil.rmtree(directory, ignore_errors=True)


def metrics_multiprocess_directory() -> Path | None:
    """The directory the workers share request counts in, if there is one to use."""
    value = os.environ.get("PROMETHEUS_MULTIPROC_DIR")
    if not value or not get_api_settings().metrics_enabled:
        return None
    directory = Path(value)
    return directory if directory.is_dir() else None
