"""When backups that were switched off deserve a reminder."""

from datetime import timedelta
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from datetime import datetime

# Long enough to pause backups for a while on purpose without being told off.
REMIND_AFTER = timedelta(days=30)


def switched_off_warning(
    *, newest: datetime | None, last_scheduled: datetime | None, now: datetime
) -> str | None:
    """What to say while scheduled backups are off, or None when all is well.

    `newest` is the newest backup a person or the schedule made, and `last_scheduled`
    when the backup job last succeeded. An instance with neither is left alone: it may
    be backed up some other way.
    """
    if newest is None:
        if last_scheduled is None:
            return None
        return "Backups are switched off, and none of the earlier ones can be found."
    if now - newest <= REMIND_AFTER:
        return None
    days = (now - newest).days
    return f"Backups are switched off, and the last one was {days} days ago."
