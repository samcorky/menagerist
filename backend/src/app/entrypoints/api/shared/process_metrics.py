"""Save what this process has counted, so a scrape anywhere can add it up.

Every web worker and every scheduler worker runs this beside its real work: it saves
the process's counts each minute and once more as it stops.
"""

import asyncio
import contextlib
from typing import TYPE_CHECKING, Final

import structlog

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.modules.system.adapters.persistence.unit_of_work import create_system_uow
from app.modules.system.application.record_process_metrics import (
    RecordProcessMetrics,
    RecordProcessMetricsCommand,
)
from app.modules.system.domain.metrics import ProcessSample, SampleKind
from app.platform.config.api import get_api_settings
from app.platform.database import get_session_factory
from app.platform.metrics import counted_samples
from app.shared_kernel.actor import SYSTEM_ACTOR

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

logger = structlog.get_logger()

SAVE_INTERVAL_SECONDS: Final = 60.0

_KINDS: Final = frozenset(kind.value for kind in SampleKind)


def _samples() -> tuple[ProcessSample, ...]:
    """This process's counts; a kind that cannot be added up is left out."""
    return tuple(
        ProcessSample(
            family=family,
            kind=SampleKind(kind),
            help=help_text,
            name=name,
            labels=labels,
            value=value,
        )
        for family, kind, help_text, name, labels, value in counted_samples()
        if kind in _KINDS
    )


async def save_process_metrics(process_id: str) -> None:
    """Save this process's counts now; a failure is only logged."""
    try:
        use_case = RecordProcessMetrics(
            create_system_uow(get_session_factory()), get_access_guard()
        )
        await use_case.handle(
            RecordProcessMetricsCommand(process_id=process_id, samples=_samples()),
            SYSTEM_ACTOR,
        )
    except Exception:
        logger.warning("process metrics not saved", exc_info=True)


async def _save_every_minute(process_id: str) -> None:
    while True:
        await asyncio.sleep(SAVE_INTERVAL_SECONDS)
        await save_process_metrics(process_id)


@contextlib.asynccontextmanager
async def saving_process_metrics(process_id: str) -> AsyncIterator[None]:
    """Save the counts every minute while inside, and once more on leaving.

    Does nothing while the deployment has metrics off.
    """
    if not get_api_settings().metrics_enabled:
        yield
        return
    task = asyncio.create_task(_save_every_minute(process_id))
    try:
        yield
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
        await save_process_metrics(process_id)
