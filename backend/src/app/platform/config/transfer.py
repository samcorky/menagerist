from functools import lru_cache
from typing import Annotated

from pydantic import Field

from app.platform.config._base import MenageristBaseSettings
from app.platform.config._markers import Tunable
from app.platform.config._types import ByteLimit, Cron, Duration, DurationConstraints


class TransferSettings(MenageristBaseSettings, group="transfer", label="Imports"):
    """How large uploaded import files may be, and how long they are kept."""

    import_ttl: Annotated[
        Duration,
        DurationConstraints(ge="1 h"),
        Field(
            description=(
                "How long to keep an uploaded file and its import's result, "
                + "written as a time such as 24 h. A file is removed as soon as its "
                + "import finishes; one never imported is removed after this long. At "
                + "least 1 h."
            ),
        ),
    ] = "24 h"
    max_file_size: ByteLimit = Field(
        default=2 * 1024 * 1024 * 1024,
        gt=0,
        description=(
            "Largest file of exported items, with its pictures and files, that can be "
            + "imported, written as a size such as 2 GiB. It is also the most such a "
            + "file may unpack to. A plain number is bytes. A CSV has its own limit of "
            + "50 MB."
        ),
    )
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
