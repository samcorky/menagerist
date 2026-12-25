"""When backups that were switched off deserve a reminder."""

from datetime import timedelta
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from datetime import datetime

# Long enough to pause backups for a while on purpose without being told off.
REMIND_AFTER = timedelta(days=30)


def switched_off_warning(*, newest: datetime | None, now: datetime) -> str | None:
    """What to say while scheduled backups are off, or None when all is well.

    An instance that never made a backup is left alone: it may be backed up some other
    way.
    """
    if newest is None or now - newest <= REMIND_AFTER:
        return None
    days = (now - newest).days
    return f"Backups are switched off, and the last one was {days} days ago."
