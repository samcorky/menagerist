import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.entrypoints.api.shared.access_guard import RoleAccessGuard
from app.entrypoints.api.shared.access_policy import OwnerAccessPolicy
from app.entrypoints.api.shared.authorisation import RoleAuthorisationAdapter
from app.modules.system.adapters.persistence.in_memory_process_metrics_store import (
    InMemoryProcessMetricsStore,
)
from app.modules.system.adapters.persistence.unit_of_work import (
    create_in_memory_system_uow,
)
from app.modules.system.application.record_process_metrics import (
    RecordProcessMetrics,
    RecordProcessMetricsCommand,
)
from app.modules.system.domain.metrics import RETIRED_PROCESS, ProcessSample, SampleKind
from app.shared_kernel.actor import SYSTEM_ACTOR, Actor
from app.shared_kernel.errors import ForbiddenError

GUARD = RoleAccessGuard(RoleAuthorisationAdapter(), OwnerAccessPolicy())
ADMIN = Actor(id=uuid.UUID(int=1), roles=frozenset({"admin"}))


def _counted(value: float, service: str = "tmdb") -> tuple[ProcessSample, ...]:
    return (
        ProcessSample(
            family="menagerist_outbound_requests",
            kind=SampleKind.COUNTER,
            help="Requests made to other services.",
            name="menagerist_outbound_requests_total",
            labels=(("service", service), ("status_class", "2xx")),
            value=value,
        ),
    )


def _use_case(store: InMemoryProcessMetricsStore) -> RecordProcessMetrics:
    return RecordProcessMetrics(
        create_in_memory_system_uow(process_metrics=store), GUARD
    )


async def test_a_process_saves_its_counts_in_its_own_entry() -> None:
    """Saving again replaces the process's counts; nothing is retired."""
    store = InMemoryProcessMetricsStore()
    use_case = _use_case(store)

    for value in (1, 5):
        await use_case.handle(
            RecordProcessMetricsCommand(process_id="web-a", samples=_counted(value)),
            SYSTEM_ACTOR,
        )

    assert set(store.entries) == {"web-a"}
    assert store.entries["web-a"][1] == _counted(5)


async def test_a_stopped_process_is_added_into_the_retired_total() -> None:
    """Its counts are kept, so the totals do not fall when a process restarts."""
    store = InMemoryProcessMetricsStore()
    long_ago = datetime.now(UTC) - timedelta(hours=1)
    await store.save(RETIRED_PROCESS, _counted(10), long_ago - timedelta(days=9))
    await store.save("web-old", _counted(7), long_ago)
    await store.save("web-older", _counted(2, "discogs"), long_ago)

    await _use_case(store).handle(
        RecordProcessMetricsCommand(process_id="web-new", samples=_counted(1)),
        SYSTEM_ACTOR,
    )

    assert set(store.entries) == {RETIRED_PROCESS, "web-new"}
    retired = store.entries[RETIRED_PROCESS][1]
    assert [(dict(s.labels)["service"], s.value) for s in retired] == [
        ("tmdb", 17.0),
        ("discogs", 2.0),
    ]


async def test_a_person_cannot_record_counts() -> None:
    """Only the processes themselves save, with no person behind them."""
    with pytest.raises(ForbiddenError):
        await _use_case(InMemoryProcessMetricsStore()).handle(
            RecordProcessMetricsCommand(process_id="web-a", samples=()), ADMIN
        )
