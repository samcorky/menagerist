import uuid
from datetime import UTC, datetime, timedelta

import pytest

from app.entrypoints.api.shared.access_guard import RoleAccessGuard
from app.entrypoints.api.shared.access_policy import OwnerAccessPolicy
from app.entrypoints.api.shared.authorisation import RoleAuthorisationAdapter
from app.modules.system.adapters.persistence.in_memory_process_metrics_store import (
    InMemoryProcessMetricsStore,
)
from app.modules.system.adapters.platform.in_memory_app_info_adapter import (
    InMemoryAppInfoAdapter,
)
from app.modules.system.adapters.platform.in_memory_metrics_reader import (
    InMemoryMetricsReader,
)
from app.modules.system.application.get_metrics import (
    GetMetrics,
    GetMetricsQuery,
    MetricsSources,
)
from app.modules.system.domain.app_info import AppInfo
from app.modules.system.domain.metrics import (
    RETIRED_PROCESS,
    JobRunCount,
    JobSuccess,
    MetricsDisabledError,
    MetricsSnapshot,
    ProcessSample,
    SampleKind,
)
from app.shared_kernel.actor import SYSTEM_ACTOR, Actor
from app.shared_kernel.errors import ForbiddenError, NotFoundError

GUARD = RoleAccessGuard(RoleAuthorisationAdapter(), OwnerAccessPolicy())
ADMIN = Actor(id=uuid.UUID(int=1), roles=frozenset({"admin"}))
MEMBER = Actor(id=uuid.UUID(int=2), roles=frozenset({"member"}))
SNAPSHOT = MetricsSnapshot(
    job_runs=(JobRunCount(job="backup", status="succeeded", count=3),),
    job_last_success=(
        JobSuccess(job="backup", at=datetime(2026, 12, 1, 3, 0, tzinfo=UTC)),
    ),
    items=12,
    users=2,
    media_bytes=2048,
    database_bytes=4096,
)


def _use_case(
    *, enabled: bool, store: InMemoryProcessMetricsStore | None = None
) -> GetMetrics:
    return GetMetrics(
        MetricsSources(
            reader=InMemoryMetricsReader(SNAPSHOT),
            app_info=InMemoryAppInfoAdapter(
                AppInfo(name="menagerist", version="1.2.3", migration_head=("abc",))
            ),
            process_metrics=store or InMemoryProcessMetricsStore(),
            enabled=enabled,
        ),
        GUARD,
    )


def _requests(count: float) -> tuple[ProcessSample, ...]:
    return (
        ProcessSample(
            family="menagerist_outbound_requests",
            kind=SampleKind.COUNTER,
            help="Requests made to other services.",
            name="menagerist_outbound_requests_total",
            labels=(("service", "tmdb"), ("status_class", "2xx")),
            value=count,
        ),
    )


async def test_the_counts_of_every_running_and_retired_process_are_added_up() -> None:
    """Running processes and the retired total count; a stopped one does not."""
    store = InMemoryProcessMetricsStore()
    now = datetime.now(UTC)
    await store.save("web-a", _requests(3), now)
    await store.save("worker-b", _requests(4), now - timedelta(minutes=1))
    await store.save(RETIRED_PROCESS, _requests(10), now - timedelta(days=30))
    # Stopped long ago and not yet folded in: left out rather than counted twice.
    await store.save("web-gone", _requests(99), now - timedelta(hours=1))

    metrics = await _use_case(enabled=True, store=store).handle(
        GetMetricsQuery(), ADMIN
    )

    assert [sample.value for sample in metrics.counted] == [17.0]


@pytest.mark.parametrize("actor", [ADMIN, SYSTEM_ACTOR])
async def test_an_administrator_reads_the_snapshot_and_version(actor: Actor) -> None:
    """Holders of the permission get what the reader found and the version."""
    metrics = await _use_case(enabled=True).handle(GetMetricsQuery(), actor)

    assert metrics.version == "1.2.3"
    assert metrics.snapshot == SNAPSHOT


async def test_a_member_is_refused() -> None:
    """Metrics are for administrators."""
    with pytest.raises(ForbiddenError):
        await _use_case(enabled=True).handle(GetMetricsQuery(), MEMBER)


async def test_a_token_needs_the_grant_as_well_as_an_administrator() -> None:
    """A token's grants cap what its owner holds."""
    without = Actor(
        id=ADMIN.id, roles=ADMIN.roles, grants=frozenset({"graph:item:read"})
    )
    with_grant = Actor(
        id=ADMIN.id, roles=ADMIN.roles, grants=frozenset({"system:metrics:read"})
    )

    with pytest.raises(ForbiddenError):
        await _use_case(enabled=True).handle(GetMetricsQuery(), without)
    result = await _use_case(enabled=True).handle(GetMetricsQuery(), with_grant)
    assert result.snapshot == SNAPSHOT


async def test_a_member_holding_the_grant_is_still_refused() -> None:
    """The owner must hold the permission too, so a member's token cannot read."""
    token = Actor(
        id=MEMBER.id, roles=MEMBER.roles, grants=frozenset({"system:metrics:read"})
    )

    with pytest.raises(ForbiddenError):
        await _use_case(enabled=True).handle(GetMetricsQuery(), token)


async def test_metrics_that_are_off_are_not_found_for_an_administrator() -> None:
    """The deployment decides: off answers not found."""
    with pytest.raises(MetricsDisabledError) as caught:
        await _use_case(enabled=False).handle(GetMetricsQuery(), ADMIN)

    assert isinstance(caught.value, NotFoundError)


async def test_the_permission_is_checked_before_the_setting() -> None:
    """A member learns nothing about whether metrics are on."""
    with pytest.raises(ForbiddenError):
        await _use_case(enabled=False).handle(GetMetricsQuery(), MEMBER)
