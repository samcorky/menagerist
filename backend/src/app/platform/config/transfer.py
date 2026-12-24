from functools import lru_cache
from typing import Annotated, ClassVar

from pydantic import Field

from app.platform.config._base import MenageristBaseSettings
from app.platform.config._markers import Tunable
from app.platform.config._types import Cron, Duration, within


class TransferSettings(MenageristBaseSettings, group="transfer", label="Imports"):
    """How long uploaded import files are kept."""

    retired: ClassVar[dict[str, str]] = {
        "import_ttl_hours": "import_ttl",
    }

    import_ttl: Annotated[
        Duration,
        within("1 h"),
        Field(
            description=(
                "How long to keep an uploaded CSV file and its import's result, "
                + "written as a time such as 24 h. A file is removed as soon as its "
                + "import finishes; one never imported is removed after this long. At "
                + "least 1 h."
            ),
        ),
    ] = "24 h"
    prune_imports_schedule: Annotated[
        Cron,
        Field(
            title="Uploaded import files clean-up schedule",
            description=(
                "Cron expression for removing expired uploaded import files, in the "
                + "instance timezone. Empty disables the job."
            ),
        ),
        Tunable(),
    ] = "15 * * * *"


@lru_cache(maxsize=1)
def get_transfer_settings() -> TransferSettings:
    """Return the cached transfer settings."""
    return TransferSettings()
