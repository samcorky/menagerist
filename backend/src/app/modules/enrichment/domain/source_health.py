"""How a source has been answering, from the outcome of the calls people made.

Nothing here asks a source anything: each real lookup records whether it worked, and
the Status page reads the latest. One failure is ordinary on the open internet, so a
source only counts as failing after several in a row with no success between.
"""

from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Final

FAILURES_BEFORE_WARNING: Final = 3
# The longest a source may ask to be left alone, so a mistaken header cannot
# switch it off for days.
MAX_PAUSE: Final = timedelta(hours=1)


class SourceFailure(StrEnum):
    """Why a call to a source did not work, without anything that was asked."""

    UNREACHABLE = "unreachable"
    TIMEOUT = "timeout"
    RATE_LIMITED = "rate-limited"
    UNREADABLE = "unreadable"
    KEY_MISSING = "key-missing"
    KEY_REJECTED = "key-rejected"


@dataclass(frozen=True, kw_only=True)
class SourceHealth:
    """The latest outcomes of calls to one source.

    `failure_streak` counts failures since the last success. `paused_until` is when
    a source that asked for time may be sent something again. A source with no
    recorded calls has every field empty.
    """

    last_success_at: datetime | None = None
    last_failure_at: datetime | None = None
    last_failure: SourceFailure | None = None
    failure_streak: int = 0
    paused_until: datetime | None = None

    def paused(self, until: datetime) -> SourceHealth:
        """Return the record with a pause to `until`; the longer pause stands."""
        if self.paused_until and self.paused_until >= until:
            return self
        return replace(self, paused_until=until)

    def pause_left(self, now: datetime) -> timedelta | None:
        """How long the source is still to be left alone, or `None` when it is not."""
        if self.paused_until is None or self.paused_until <= now:
            return None
        return self.paused_until - now

    def succeeded(self, at: datetime) -> SourceHealth:
        """Return the record after a call that worked."""
        return replace(self, last_success_at=at, failure_streak=0)

    def failed(self, failure: SourceFailure, at: datetime) -> SourceHealth:
        """Return the record after a call that failed for `failure`."""
        return replace(
            self,
            last_failure_at=at,
            last_failure=failure,
            failure_streak=self.failure_streak + 1,
        )

    @property
    def is_failing(self) -> bool:
        """Whether enough calls in a row have failed to be worth a warning."""
        return self.failure_streak >= FAILURES_BEFORE_WARNING

    @property
    def last_call_at(self) -> datetime | None:
        """When the source was last asked anything, or None when never."""
        times = [t for t in (self.last_success_at, self.last_failure_at) if t]
        return max(times) if times else None
