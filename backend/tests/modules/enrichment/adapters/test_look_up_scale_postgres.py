"""The lookup over a real database holding a great many types and matches."""

import time
import uuid
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest
from sqlalchemy import event

from app.modules.enrichment.adapters.persistence.models import (
    EnrichmentLinkModel,
    TypeSourceModel,
)
from app.modules.enrichment.adapters.persistence.unit_of_work import (
    build_enrichment_repos,
)
from app.modules.enrichment.adapters.platform.in_memory_provider_settings import (
    InMemoryProviderSettings,
)
from app.modules.enrichment.adapters.providers.in_memory_provider import (
    InMemoryEnrichmentProvider,
)
from app.modules.enrichment.application.look_up_records import (
    LookUpRecords,
    LookUpRecordsQuery,
)
from app.modules.enrichment.application.registry import ProviderRegistry
from app.modules.enrichment.domain.provider import ProviderInfo, RecordKind
from app.shared_kernel.access_guard import InMemoryAccessGuard
from app.shared_kernel.actor import Actor

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

pytestmark = pytest.mark.integration

ME = Actor(id=uuid.uuid4(), roles=frozenset({"member"}))
OTHER = uuid.uuid4()
KINDS = ("movie", "tv", "person")
NOW = datetime(2026, 12, 1, tzinfo=UTC)


def _provider() -> InMemoryEnrichmentProvider:
    info = ProviderInfo(
        key="films",
        label="Film database",
        kinds=tuple(RecordKind(key=kind, label=kind.title()) for kind in KINDS),
    )
    return InMemoryEnrichmentProvider(
        info,
        {
            kind: {f"{kind}-{n}": (f"Matrix {n}", {}) for n in range(30)}
            for kind in KINDS
        },
    )


def _seed(session: AsyncSession, owner: uuid.UUID, types: int, links: int) -> None:
    """Add `types` item types, each using one kind, and `links` matches to movie-0."""
    session.add_all(
        TypeSourceModel(
            id=uuid.uuid4(),
            owner_id=owner,
            type_id=uuid.uuid4(),
            provider="films",
            kind=KINDS[number % len(KINDS)],
            mapping={},
            position=0,
            created_at=NOW,
            updated_at=NOW,
        )
        for number in range(types)
    )
    session.add_all(
        EnrichmentLinkModel(
            id=uuid.uuid4(),
            owner_id=owner,
            item_id=uuid.uuid4(),
            provider="films",
            kind="movie",
            external_id="movie-0",
            fields={},
            fetched_at=NOW,
            created_at=NOW,
            updated_at=NOW,
        )
        for _ in range(links)
    )


async def _look_up(session: AsyncSession) -> tuple[list, int, float]:  # type: ignore[type-arg]
    """Run a lookup, and say how many SQL statements it made and how long it took."""
    await session.flush()
    lookup = LookUpRecords(
        build_enrichment_repos(session),
        InMemoryAccessGuard(),
        ProviderRegistry([_provider()]),
        InMemoryProviderSettings(["films"]),
    )
    statements: list[str] = []
    bind = session.sync_session.get_bind()

    def count(conn, cursor, statement, parameters, context, executemany):  # type: ignore[no-untyped-def]  # noqa: ANN001, ANN202
        statements.append(statement)

    event.listen(bind, "before_cursor_execute", count)
    started = time.perf_counter()
    try:
        groups = await lookup.handle(LookUpRecordsQuery(text="matrix"), ME)
    finally:
        event.remove(bind, "before_cursor_execute", count)
    return groups, len(statements), time.perf_counter() - started


async def test_the_work_done_does_not_grow_with_the_types_and_matches(
    db_session: AsyncSession,
) -> None:
    """A few rows and thousands of rows cost the same number of statements."""
    _seed(db_session, ME.id, types=3, links=2)
    _, few_statements, _ = await _look_up(db_session)

    _seed(db_session, ME.id, types=3000, links=3000)
    _seed(db_session, OTHER, types=3000, links=3000)
    groups, many_statements, elapsed = await _look_up(db_session)

    # One read of the types' sources, and one read of matches for each group.
    assert many_statements == few_statements
    assert many_statements <= 1 + len(KINDS)
    assert elapsed < 3.0
    assert sum(len(g.type_ids) for g in groups) == 3003
    movies = next(g for g in groups if g.kind == "movie")
    matched = {r.candidate.external_id: len(r.item_ids) for r in movies.records}
    assert matched["movie-0"] == 3002
    assert len(groups) == len(KINDS)


async def test_another_persons_rows_are_never_read_into_the_answer(
    db_session: AsyncSession,
) -> None:
    """Thousands of rows that belong to someone else add nothing to the answer."""
    _seed(db_session, OTHER, types=2000, links=2000)

    groups, _, _ = await _look_up(db_session)

    assert groups == []
