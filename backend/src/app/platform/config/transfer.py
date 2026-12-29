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
                "How long to keep an uploaded file that is never imported, written "
                + "as a time such as 24 h. A file is removed as soon as its import "
                + "finishes; the import's result is kept as long as deleted items "
                + "are, so it can be undone. At least 1 h."
            ),
        ),
    ] = "24 h"
    max_file_size: ByteLimit = Field(
        default=2 * 1024 * 1024 * 1024,
        gt=0,
        description=(
            "Largest zip that can be imported, of exported items or of a CSV with its "
            + "pictures, written as a size such as 2 GiB. It is also the most such a "
            + "zip may unpack to. A plain number is bytes. A CSV has its own limit of "
            + "50 MB."
        ),
    )
    fetch_linked_files: bool = Field(
        default=True,
        description=(
            "Whether a CSV import fetches the pictures and files its cells give the "
            + "web addresses of, from the public internet only. Off, a web address in "
            + "a column of files is listed as not usable, for an instance that should "
            + "not connect out."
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
